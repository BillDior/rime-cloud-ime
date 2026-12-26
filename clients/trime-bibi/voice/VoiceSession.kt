// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.link

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.ScheduledThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

internal enum class VoiceMode(val label: String) {
    HOME("家庭 Qwen 优先，失败用本地"), LOCAL("仅本地 X-ASR"), COMPAT("兼容说点啥（AIDL）")
}

internal interface SpeechEngine {
    fun start()
    fun push(frame: ByteArray)
    fun finish()
    fun close(cancel: Boolean)
}

internal interface EngineEvents {
    fun ready()
    fun preview(text: String)
    fun finalResult(text: String)
    fun failed(reason: String)
}

internal interface VoiceEvents {
    fun preview(text: String) {}
    fun notice(message: String) {}
    fun limit() {}
    fun done(result: VoiceResult)
}

internal data class VoiceResult(
    val source: String, val text: String, val error: String?, val fallback: String?,
    val handshake: Long?, val load: Long?, val first: Long?, val tail: Long?, val bytes: Int,
    val previewProfile: String? = null, val recoveredPreview: Boolean = false
) {
    fun metrics() = "$source · 握手 ${handshake ?: "—"} / 加载 ${load ?: "—"} / 首字 ${first ?: "—"} / 定稿 ${tail ?: "—"} ms" +
        (if (recoveredPreview) "\n未收到有效定稿，已保留上次预览" else "") +
        (previewProfile?.let { "\n家庭预览  $it" } ?: "") +
        (fallback?.let { "\n回退原因  $it" } ?: "")
}

/** All state below belongs to one serial executor. The recorder never waits for decoding. */
internal class VoiceSession(
    private val mode: VoiceMode,
    private val events: VoiceEvents,
    private val create: (Boolean, EngineEvents) -> SpeechEngine,
    private val clock: () -> Long = SystemClock::elapsedRealtime,
    private val queue: ((() -> Unit) -> Unit) = { action -> serial.execute(action) },
    private val later: ((Long, () -> Unit) -> Unit)? = null,
    private val ui: ((() -> Unit) -> Unit) = { action -> main.post(action) }
) {
    companion object {
        const val MAX_BYTES = 45 * 32000
        private val serial = ScheduledThreadPoolExecutor(1).apply { removeOnCancelPolicy = true }
        private val main by lazy { Handler(Looper.getMainLooper()) }
        fun production(context: Context, mode: VoiceMode, events: VoiceEvents, simulate: Boolean = false): VoiceSession {
            val app = context.applicationContext
            return VoiceSession(mode, events, { local, sink ->
                if (local) LocalSpeech(app, sink) else QwenRealtime(app, sink, simulate)
            })
        }
    }

    private val cancelled = AtomicBoolean()
    private val timers = mutableListOf<ScheduledFuture<*>>()
    private fun schedule(ms: Long, action: () -> Unit) {
        if (later != null) later.invoke(ms, action)
        else timers += serial.schedule(action, ms, TimeUnit.MILLISECONDS)
    }
    private val frames = ArrayList<ByteArray>(2250)
    private var engine: SpeechEngine? = null
    private var epoch = 0
    private var ready = false
    private var sent = 0
    private var committed = false
    private var terminal = false
    private var local = false
    private var total = 0
    private var hasSignal = false
    private var draft: String? = null
    private var draftSource = ""
    private var pendingFailure: String? = null
    private var warned = false
    private var fallback: String? = null
    private var startTime = 0L
    private var engineTime = 0L
    private var stopTime: Long? = null
    private var first: Long? = null
    private var handshake: Long? = null
    private var previewProfile: String? = null
    private var load: Long? = null

    private fun notifyUi(block: () -> Unit) = ui { if (!cancelled.get()) block() }

    fun start() = queue {
        if (epoch != 0 || cancelled.get() || terminal) return@queue
        startTime = clock()
        require(mode != VoiceMode.COMPAT)
        switch(mode == VoiceMode.LOCAL)
        schedule(40000) { if (active() && stopTime == null) warn() }
        schedule(45000) { if (active() && stopTime == null) limit() }
    }

    private fun active() = !terminal && !cancelled.get()
    private fun warn() {
        if (!warned) notifyUi { events.notice("本次最多 45 秒，即将自动结束") }
        warned = true
    }

    private fun limit() {
        notifyUi { events.limit() }
        release()
    }

    // The array is exclusively owned by this session after delivery. Index = sequence number.
    fun audio(frame: ByteArray) = queue {
        if (!active() || stopTime != null || frame.size < 2) return@queue
        val size = minOf(frame.size and -2, MAX_BYTES - total)
        val data = if (frame.size == size) frame else frame.copyOf(size)
        // Let the recognizer judge quiet speech. A fixed peak threshold can
        // otherwise discard a valid result before the engine gets the tail.
        if (!hasSignal) hasSignal = data.any { it.toInt() != 0 }
        frames.add(data)
        total += size
        pump()
        if (total >= 40 * 32000) warn()
        if (total == MAX_BYTES) limit()
    }

    fun stop() = queue { release() }
    fun cancel() {
        cancelled.set(true)
        queue { if (!terminal) dispose(true) }
    }

    private fun release() {
        if (!active() || stopTime != null) return
        stopTime = clock()
        if (total == 0) return complete("", "麦克风还没采到声音，请按住后再说")
        if (!hasSignal) return complete("", "录音全程静音，请检查麦克风")
        pendingFailure?.let { return recoverOrFail(it) }
        if (!local) deadline(5000, "松手后等待超时") { true }
        else deadline(60000, "本地识别超时") { true }
        pump()
    }

    private fun deadline(ms: Long, reason: String, condition: () -> Boolean) {
        val id = epoch
        schedule(ms) { if (active() && id == epoch && condition()) failure(reason) }
    }

    private fun switch(useLocal: Boolean) {
        val id = ++epoch // invalidate before touching the old socket
        engine?.close(true)
        local = useLocal
        ready = false
        committed = false
        sent = 0
        engineTime = clock()
        val sink = object : EngineEvents {
            fun run(action: () -> Unit) = queue { if (active() && epoch == id) action() }
            override fun ready() = run {
                if (ready) return@run
                ready = true
                if (local) load = clock() - engineTime else handshake = clock() - engineTime
                (engine as? QwenRealtime)?.let {
                    previewProfile = if (it.revisable) "320 ms 起 · 可修订" else "兼容模式 · 增量"
                }
                pump()
            }
            override fun preview(text: String) = run {
                if (ready && hasSignal && text.isNotBlank()) {
                    // X-ASR replays the sentence from frame zero. Don't replace
                    // the remote draft with only its first word during catch-up.
                    if (local && draftSource == "Qwen" && text.length < (draft?.length ?: 0)) return@run
                    if (first == null) first = clock() - startTime
                    draft = text
                    draftSource = source()
                    notifyUi { events.preview(text) }
                }
            }
            override fun finalResult(text: String) = run {
                if (!committed) failure("收到过早的定稿")
                else if (text.isBlank()) failure("识别结果为空")
                else complete(text.trim(), null)
            }
            override fun failed(reason: String) = run { failure(reason) }
        }
        engine = create(useLocal, sink)
        if (!local) deadline(3000, "连接超时") { !ready }
        else if (stopTime != null) deadline(60000, "本地识别超时") { true }
        engine!!.start()
    }

    private fun pump() {
        if (!active() || !ready || committed) return
        while (sent < frames.size && active()) engine!!.push(frames[sent++])
        if (stopTime != null && active()) {
            committed = true
            if (!local) deadline(3000, "定稿超时") { true }
            engine!!.finish()
        }
    }

    private fun failure(reason: String) {
        if (local) {
            if (draft != null && stopTime == null) {
                // Failure while held must never commit before release. The user
                // can still cancel, change fields, or let the time limit fire.
                pendingFailure = reason
                ++epoch
                ready = false
                engine?.close(true)
                engine = null
                return
            }
            return recoverOrFail(reason)
        }
        fallback = (if (stopTime != null) "松手后" else if (ready) "录音中" else "连接时") + " · " + reason
        notifyUi { events.notice("$reason，正在用本地 X-ASR 识别整句") }
        switch(true)
    }

    private fun source() = if (local) "X-ASR" else "Qwen"

    private fun recoverOrFail(reason: String) {
        val saved = draft ?: return complete("", reason)
        complete(saved.trim(), null, recovered = true)
    }

    private fun complete(text: String, error: String?, recovered: Boolean = false) {
        val result = VoiceResult(if (recovered) draftSource else source(), text, error, fallback,
            handshake, load, first, stopTime?.let { clock() - it }, total, previewProfile, recovered)
        dispose(error != null || recovered)
        notifyUi { events.done(result) }
    }

    private fun dispose(abort: Boolean) {
        terminal = true
        ++epoch
        timers.forEach { it.cancel(false) }
        timers.clear()
        engine?.close(abort)
        engine = null
        draft = null
        frames.clear()
    }
}
