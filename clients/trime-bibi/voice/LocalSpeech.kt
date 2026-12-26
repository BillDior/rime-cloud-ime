// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.link

import android.content.Context
import android.util.AtomicFile
import com.k2fsa.sherpa.onnx.FeatureConfig
import com.k2fsa.sherpa.onnx.OnlineModelConfig
import com.k2fsa.sherpa.onnx.OnlineRecognizer
import com.k2fsa.sherpa.onnx.OnlineRecognizerConfig
import com.k2fsa.sherpa.onnx.OnlineStream
import com.k2fsa.sherpa.onnx.OnlineTransducerModelConfig
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.zip.ZipFile

/** All recognizer and stream operations, including release, run on decoder. */
internal object XModel {
    const val SIZE = 554376422L
    const val SHA = "56b5be59a57aa7893b98040690c87238f026cb1c9cd58db98547be9ecd43ee87"
    private const val ENCODER = "encoder-480ms.onnx"
    private const val DECODER = "decoder-480ms.onnx"
    private const val JOINER = "joiner-480ms.onnx"
    private const val TOKENS = "tokens.txt"
    private val allowed = setOf(ENCODER, DECODER, JOINER, TOKENS)
    val decoder = Executors.newSingleThreadScheduledExecutor()
    private var recognizer: OnlineRecognizer? = null
    private var streams = 0
    private var idle: ScheduledFuture<*>? = null
    private val importing = AtomicBoolean()

    private fun root(c: Context) = File(c.noBackupFilesDir, "xasr480")
    private fun pointer(c: Context) = AtomicFile(File(root(c), "active"))
    private fun active(c: Context) = runCatching {
        val id = String(pointer(c).readFully(), Charsets.US_ASCII)
        require(id == "a" || id == "b")
        File(root(c), id)
    }.getOrNull()
    @Synchronized fun installed(c: Context): Boolean {
        val dir = active(c) ?: return false
        return allowed.all { File(dir, it).length() > 0L }
    }

    private fun create(dir: File): OnlineRecognizer {
        fun path(name: String) = File(dir, name).absolutePath
        val config = OnlineRecognizerConfig().apply {
            featConfig = FeatureConfig().apply { sampleRate = 16000; featureDim = 80; dither = 0f }
            modelConfig = OnlineModelConfig().apply {
                transducer = OnlineTransducerModelConfig().apply {
                    encoder = path(ENCODER)
                    decoder = path(DECODER)
                    joiner = path(JOINER)
                }
                tokens = path(TOKENS)
                numThreads = 2
                provider = "cpu"
                debug = false
            }
            decodingMethod = "greedy_search"
            enableEndpoint = false
        }
        return OnlineRecognizer(null, config)
    }

    fun open(c: Context): OnlineRecognizer {
        check(installed(c))
        val rec = recognizer ?: create(checkNotNull(active(c))).also { recognizer = it }
        idle?.cancel(false)
        streams++
        return rec
    }

    fun releaseStream() {
        if (--streams == 0) scheduleRelease()
    }

    private fun scheduleRelease() {
        idle?.cancel(false)
        idle = decoder.schedule({ unload() }, 15, TimeUnit.MINUTES)
    }

    private fun unload() {
        if (streams == 0) {
            recognizer?.release()
            recognizer = null
        }
    }
    fun trim() { decoder.execute { unload() } }

    /** Caller supplies a SAF stream. Never use a ZIP path as a filesystem path. */
    fun install(c: Context, input: InputStream, cancelled: () -> Boolean = { false }) {
        check(importing.compareAndSet(false, true)) { "正在导入" }
        val dir = root(c)
        val zip = File(dir, "incoming.tmp")
        val stage = File(dir, "staging")
        try {
            check(dir.isDirectory || dir.mkdirs())
            stage.deleteRecursively()
            zip.delete()
            if (dir.usableSpace < 1300000000L) throw java.io.IOException("storage")
            val digest = MessageDigest.getInstance("SHA-256")
            val buf = ByteArray(128 * 1024)
            var size = 0L
            zip.outputStream().use { out ->
                while (true) {
                    check(!cancelled())
                    val n = input.read(buf)
                    if (n < 0) break
                    size += n
                    require(size <= SIZE) { "模型包大小不符" }
                    digest.update(buf, 0, n)
                    out.write(buf, 0, n)
                }
            }
            require(size == SIZE && digest.digest().joinToString("") { "%02x".format(it) } == SHA) {
                "模型校验失败，请选择指定的 X-ASR 中英 480 ms ZIP"
            }
            check(stage.mkdir())
            ZipFile(zip).use { source ->
                val seen = mutableSetOf<String>()
                var expanded = 0L
                require(source.size() == allowed.size)
                for (e in source.entries()) {
                    require(e.name in allowed && seen.add(e.name) && !e.isDirectory && e.size in 1..700000000L)
                    val target = File(stage, e.name)
                    source.getInputStream(e).use { stream ->
                        target.outputStream().use { out ->
                            while (true) {
                                check(!cancelled())
                                val n = stream.read(buf)
                                if (n < 0) break
                                expanded += n
                                require(expanded <= 700000000L)
                                out.write(buf, 0, n)
                            }
                        }
                    }
                    require(target.length() == e.size)
                }
                require(seen == allowed)
            }
            val sample = c.assets.open("zrm17/sample-0.pcm").use { it.readBytes() }
            decoder.submit {
                check(streams == 0 && !cancelled())
                unload()
                val rec = create(stage)
                var keep = false
                try {
                    val stream = rec.createStream()
                    try {
                        val text = decode(rec, stream, sample, true, cancelled)
                        check(text.isNotBlank() && !cancelled())
                    } finally { stream.release() }
                    synchronized(this) {
                        val old = active(c)
                        val target = File(dir, if (old?.name == "a") "b" else "a")
                        target.deleteRecursively()
                        check(stage.renameTo(target))
                        val file = pointer(c)
                        val output = file.startWrite()
                        try {
                            output.write(target.name.toByteArray(Charsets.US_ASCII))
                            file.finishWrite(output)
                        } catch (e: Exception) {
                            file.failWrite(output)
                            throw e
                        }
                        recognizer = rec
                        keep = true
                        scheduleRelease()
                        old?.deleteRecursively()
                    }
                } finally { if (!keep) rec.release() }
            }.get()
        } finally {
            zip.delete()
            stage.deleteRecursively()
            importing.set(false)
        }
    }

    fun decode(rec: OnlineRecognizer, stream: OnlineStream, data: ByteArray?, finish: Boolean, cancel: () -> Boolean): String {
        fun drain() {
            while (!cancel() && rec.isReady(stream)) rec.decode(stream)
        }
        if (data != null) {
            val samples = FloatArray(data.size / 2) { i ->
                ((data[2*i+1].toInt() shl 8) or (data[2*i].toInt() and 255)) / 32768f
            }
            stream.acceptWaveform(samples, 16000)
            drain()
        }
        if (finish && !cancel()) {
            repeat(2) {
                stream.acceptWaveform(FloatArray(7680), 16000)
                drain()
            }
            stream.inputFinished()
            drain()
        }
        return rec.getResult(stream).text.trim()
    }
}

internal class LocalSpeech(private val context: Context, private val events: EngineEvents) : SpeechEngine {
    private val closed = AtomicBoolean()
    private var rec: OnlineRecognizer? = null
    private var stream: OnlineStream? = null
    private var previous = ""
    private var failed = false

    private fun submit(action: () -> Unit) {
        XModel.decoder.execute {
            if (!closed.get() && !failed) {
                try { action() } catch (_: Throwable) {
                    failed = true
                    events.failed("本地识别失败，请检查内存或重新导入模型")
                }
            }
        }
    }
    override fun start() = submit {
        if (!XModel.installed(context)) {
            events.failed("离线兜底未就绪，请在常规 → 语音输入中导入模型")
        } else {
            rec = XModel.open(context)
            stream = rec!!.createStream()
            events.ready()
        }
    }
    override fun push(frame: ByteArray) = submit {
        val text = XModel.decode(rec!!, stream!!, frame, false, closed::get)
        if (text.isNotBlank() && text != previous) {
            previous = text
            events.preview(text)
        }
    }
    override fun finish() = submit {
        events.finalResult(XModel.decode(rec!!, stream!!, null, true, closed::get))
    }
    override fun close(cancel: Boolean) {
        if (closed.compareAndSet(false, true)) XModel.decoder.execute {
            try { stream?.release() } finally {
                if (rec != null) XModel.releaseStream()
                stream = null
                rec = null
            }
        }
    }
}
