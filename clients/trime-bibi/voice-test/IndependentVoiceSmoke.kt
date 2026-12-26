// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime

import android.content.Context
import android.os.Bundle
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import com.osfans.trime.link.*
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import java.io.ByteArrayInputStream
import java.io.File
import org.json.JSONObject

object IndependentVoiceSmoke {
    @JvmStatic fun inline(c: Context) {
        val field = EditText(c).apply { setText("已有。"); setSelection(length()) }
        val ic = checkNotNull(field.onCreateInputConnection(EditorInfo()))
        val draft = VoiceInputDraft(ic, true)
        var commits = 0
        lateinit var engine: Replay
        val turn = VoiceSession(VoiceMode.HOME, object : VoiceEvents {
            override fun preview(text: String) { draft.update(ic, text) }
            override fun done(result: VoiceResult) {
                draft.finish(ic, result.text) { text -> commits++; ic.commitText(text, 1) }
            }
        }, { _, events -> Replay(events).also { engine = it } }, { 0L }, { it() }, { _, _ -> }, { it() })
        turn.start()
        turn.audio(byteArrayOf(4,5))
        val parser = RealtimeMessages(engine.sink)
        parser.accept("""{"type":"session.updated","session":{"zrm17_preview":"revisable-v1"}}""")
        fun revise(text: String) {
            parser.accept(JSONObject().put("type","conversation.item.input_audio_transcription.preview")
                .put("item_id", "a").put("transcript", text).toString())
        }
        fun segment(id: String, text: String) {
            parser.accept(JSONObject().put("type","conversation.item.input_audio_transcription.delta")
                .put("item_id", id).put("delta", text).toString())
        }
        revise("金")
        check(field.text.toString() == "已有。金" && commits == 0)
        revise("今天")
        check(field.text.toString() == "已有。今天")
        segment("a", "出发。")
        segment("b", "下一站广州")
        check(field.text.toString() == "已有。今天出发。下一站广州" && commits == 0)
        turn.stop()
        engine.sink.finalResult("今天出发。下一站，广州。")
        engine.sink.finalResult("重复")
        check(commits == 1 && field.text.toString() == "已有。今天出发。下一站，广州。")

        val saved = VoiceInputDraft(ic, true)
        val rescue = VoiceSession(VoiceMode.HOME, object : VoiceEvents {
            override fun preview(text: String) { saved.update(ic, text) }
            override fun done(result: VoiceResult) {
                check(result.recoveredPreview && result.error == null)
                saved.finish(ic, result.text) { text -> commits++; ic.commitText(text, 1) }
            }
        }, { _, events -> Replay(events).also { engine = it } }, { 0L }, { it() }, { _, _ -> }, { it() })
        rescue.start()
        rescue.audio(byteArrayOf(90, 0))
        val remote = engine.sink
        remote.ready()
        remote.preview("再见")
        remote.preview("再见啦")
        rescue.stop()
        remote.finalResult("")
        engine.sink.ready()
        engine.sink.preview("再")
        engine.sink.finalResult(" ")
        remote.finalResult("迟到")
        check(commits == 2 && field.text.toString() == "已有。今天出发。下一站，广州。再见啦")
    }

    private class Replay(val sink: EngineEvents) : SpeechEngine {
        val frames = ArrayList<ByteArray>()
        var commits = 0
        var cancelled = false
        override fun start() {}
        override fun push(frame: ByteArray) { frames.add(frame) }
        override fun finish() { check(++commits == 1) }
        override fun close(cancel: Boolean) { cancelled = cancel }
    }

    private class Harness(mode: VoiceMode = VoiceMode.HOME) : VoiceEvents {
        var now = 0L
        val deadlines = mutableListOf<Pair<Long, () -> Unit>>()
        val engines = mutableListOf<Replay>()
        val history = mutableListOf<String>()
        val results = mutableListOf<VoiceResult>()
        var limited = 0
        val turn = VoiceSession(mode, this,
            { local, sink ->
                check(local == (mode == VoiceMode.LOCAL || engines.isNotEmpty()))
                Replay(sink).also { engines.add(it) }
            }, { now }, { it() }, { ms, fn -> deadlines += (now + ms) to fn }, { it() })
        val first get() = engines.first()
        val last get() = engines.last()
        init { turn.start() }
        fun frame(i: Int) = turn.audio(byteArrayOf(i.toByte(), 4))
        fun advance(ms: Long) {
            now += ms
            for (alarm in deadlines.filter { it.first <= now }.sortedBy { it.first }) {
                deadlines.remove(alarm)
                alarm.second()
            }
        }
        override fun preview(text: String) { history += text }
        override fun limit() { limited++ }
        override fun done(result: VoiceResult) {
            check(results.isEmpty())
            results += result
        }
    }

    private fun protocol() {
        val h = Harness()
        val messages = RealtimeMessages(h.first.sink)
        fun send(name: String, field: String, text: String) {
            messages.accept(JSONObject().put("type", "conversation.item.input_audio_transcription.$name")
                .put("item_id","i").put(field,text).toString())
        }
        h.frame(0)
        h.frame(1)
        h.turn.stop()
        check(h.first.frames.isEmpty() && h.first.commits == 0)
        messages.accept("""{"type":"session.updated"}""")
        check(h.first.frames.size == 2 && h.first.commits == 1)
        send("delta","delta","上海")
        send("delta","delta","浦东")
        messages.accept("""{"type":"input_audio_buffer.committed"}""")
        check(h.results.isEmpty())
        send("completed","transcript","上海浦东。")
        send("completed","transcript","重复")
        h.first.sink.failed("迟到")
        h.advance(60000)
        check(h.history == listOf("上海","上海浦东"))
        check(h.results.single().text == "上海浦东。" && h.engines.size == 1)
        check(JSONObject(QwenRealtime.UPDATE).getJSONObject("session").getJSONObject("audio")
            .getJSONObject("input").getJSONObject("format").getInt("rate") == 16000)
        check(JSONObject(QwenRealtime.UPDATE).getJSONObject("session").getString("zrm17_preview") == "revisable-v1")
        val warm = QwenRealtime.warmRequest("https://Voice.Example.com:443/")
        check(warm.method == "HEAD" && warm.url.toString() == "https://voice.example.com/")
        check(VoiceKey.normalize("https://voice.example.com:8443") == "https://voice.example.com:8443")
        for (bad in listOf("http://example.org", "https://user@host", "https://host:0",
                "https://host/other", "https://host?a", "https://host#ref")) {
            check(runCatching { VoiceKey.normalize(bad) }.isFailure)
        }
        check(warm.headers.size == 0 && warm.body == null)
    }

    private fun faults() {
        for (reason in listOf("401", "403", "404", "503", "DNS", "TLS", "拒绝", "断网", "握手超时",
            "半句断线", "慢定稿", "空结果", "松手后", "协议")) {
            val h = Harness()
            h.frame(0)
            val remote = h.first.sink
            if (reason in listOf("半句断线","慢定稿","空结果","松手后")) {
                remote.ready()
                remote.preview("远端")
            }
            h.frame(1)
            when (reason) {
                "握手超时" -> h.advance(3000)
                "慢定稿" -> { h.turn.stop(); h.advance(3001) }
                "空结果" -> { h.turn.stop(); remote.finalResult("") }
                "松手后" -> { h.turn.stop(); remote.failed(reason) }
                "协议" -> RealtimeMessages(remote).accept("bad")
                else -> remote.failed(reason)
            }
            val stopped = reason in listOf("慢定稿","空结果","松手后")
            check(h.engines.size == 2 && h.first.cancelled)
            remote.finalResult("迟到")
            h.frame(2)
            h.last.sink.ready()
            h.last.sink.preview("本地")
            h.frame(3)
            h.turn.stop()
            h.turn.stop()
            check(h.last.commits == 1)
            val expected = if (stopped) listOf(0,1) else listOf(0,1,2,3)
            check(h.last.frames.map { it[0].toInt() } == expected)
            h.last.sink.finalResult("完整")
            h.last.sink.finalResult("再来一次")
            check(h.results.single().source == "X-ASR" && h.results.single().text == "完整")
            check(h.history.last() == "本地")
        }
        Harness().run {
            frame(1); first.sink.failed("503"); last.sink.failed("损坏")
            first.sink.finalResult("过期"); check(results.single().error == "损坏" && engines.size == 2)
        }
        Harness().run {
            first.sink.ready(); frame(0); advance(4000); check(engines.size == 1)
            turn.cancel(); first.sink.failed("断网"); first.sink.finalResult("迟到"); advance(90000)
            check(results.isEmpty() && engines.size == 1)
        }
        Harness().run {
            frame(1); turn.stop(); advance(2600); first.sink.ready(); advance(2401)
            check(engines.size == 2)
            turn.cancel(); last.sink.ready(); last.sink.finalResult("迟到")
            check(results.isEmpty())
        }
        Harness(VoiceMode.LOCAL).run {
            first.sink.ready(); turn.audio(ByteArray(640)); turn.stop()
            check(results.single().text.isEmpty() && first.commits == 0)
        }
        Harness(VoiceMode.LOCAL).run {
            first.sink.ready()
            repeat(2251) { turn.audio(ByteArray(640) { 3 }) }
            check(limited == 1 && first.commits == 1 && first.frames.size == 2250)
            first.sink.finalResult("长句")
            check(results.single().bytes == 1440000)
        }
        protocol() // A new turn starts on Qwen even after a failed predecessor.
    }

    private fun releaseRecovery() {
        Harness().run {
            turn.audio(byteArrayOf(1, 0))
            turn.stop()
            advance(2800)
            first.sink.ready()
            check(first.commits == 1 && first.frames.size == 1)
            first.sink.finalResult("小声说话")
            check(results.single().text == "小声说话" && !results.single().recoveredPreview)
        }
        Harness().run {
            first.sink.ready(); frame(1); first.sink.preview("到家了")
            turn.stop(); advance(3001)
            last.sink.ready(); last.sink.preview("到")
            check(history == listOf("到家了"))
            last.sink.failed("本地出错")
            first.sink.finalResult("过时"); advance(65000)
            check(results.single().let { it.text == "到家了" && it.source == "Qwen" && it.recoveredPreview &&
                it.error == null && it.fallback?.contains("定稿超时") == true })
        }
        Harness(VoiceMode.LOCAL).run {
            first.sink.ready(); frame(1); first.sink.preview("金"); first.sink.preview("今天")
            turn.stop(); first.sink.finalResult("  ")
            check(results.single().let { it.source == "X-ASR" && it.text == "今天" && it.recoveredPreview })
        }
        for (cancel in listOf(false, true)) Harness().run {
            first.sink.ready(); frame(1); first.sink.preview("草稿")
            first.sink.failed("断开"); last.sink.failed("未导入")
            check(results.isEmpty())
            if (cancel) turn.cancel()
            turn.stop(); first.sink.finalResult("旧连接"); advance(90000)
            if (cancel) check(results.isEmpty())
            else check(results.single().text == "草稿" && results.single().recoveredPreview)
        }
        Harness().run {
            frame(1); first.sink.ready(); first.sink.preview("旧预览")
            turn.stop(); first.sink.finalResult("")
            last.sink.ready(); last.sink.finalResult("新")
            check(results.single().text == "新" && !results.single().recoveredPreview)
        }
        Harness().run {
            first.sink.ready(); turn.audio(ByteArray(640)); first.sink.preview("静音幻觉")
            turn.stop()
            check(history.isEmpty() && results.single().error != null && results.single().text.isEmpty())
        }
        Harness().run {
            turn.stop()
            check(results.single().error != null && first.commits == 0)
        }
        Harness().run {
            frame(2); first.sink.ready(); turn.stop(); first.sink.finalResult("")
            last.sink.ready(); last.sink.finalResult("")
            check(results.single().error != null && !results.single().recoveredPreview)
        }
    }

    private suspend fun disconnect(c: Context, pcm: ByteArray): VoiceResult {
        val result = CompletableDeferred<VoiceResult>()
        val turn = VoiceSession(VoiceMode.HOME, object : VoiceEvents {
            override fun done(value: VoiceResult) { check(result.complete(value)) }
        }, { local, events ->
            if (local) LocalSpeech(c, events)
            else object : SpeechEngine {
                var bytes = 0
                override fun start() = events.ready()
                override fun push(frame: ByteArray) {
                    bytes += frame.size
                    if (bytes == 640) events.preview("远端未确认")
                    if (bytes == 32000) events.failed("句中断线")
                }
                override fun finish() {}
                override fun close(cancel: Boolean) = events.finalResult("远端迟到")
            }
        })
        try {
            turn.start()
            var start = 0
            while (start < pcm.size) {
                val end = minOf(pcm.size, start + 640)
                turn.audio(pcm.copyOfRange(start, end))
                start = end
                if (start == 32000) kotlinx.coroutines.delay(100)
            }
            turn.stop()
            return withTimeout(65000) { result.await() }
        } finally { turn.cancel() }
    }

    @JvmStatic fun run(c: Context, bundle: Bundle, model: Boolean) {
        faults()
        releaseRecovery()
        bundle.putString("independent", "PASS 14 fault paths, release recovery, quiet input, silence, cancellation, limits, final once")
        if (!model) return
        check(c.packageName.endsWith(".typingtest"))
        VoicePrefs.set(c, VoiceMode.LOCAL)
        if (android.os.Build.VERSION.SDK_INT >= 23) {
            val fixture = java.util.UUID.randomUUID().toString()
            val origin = "https://voice.example.com"
            VoiceKey.save(c, origin, fixture)
            check(VoiceKey.origin(c) == origin && VoiceKey.read(c, origin) == fixture)
            check(runCatching { VoiceKey.read(c, "https://different.example.com") }.isFailure)
            VoiceKey.clear(c)
            check(!VoiceKey.exists(c))
        }
        val archive = File(c.cacheDir, "voice-test.zip")
        if (archive.isFile) {
            archive.inputStream().use { XModel.install(c, it) }
            check(archive.delete())
        }
        check(XModel.installed(c))
        check(runCatching { XModel.install(c, ByteArrayInputStream(byteArrayOf(7))) }.isFailure)
        check(XModel.installed(c))
        XModel.trim()
        runBlocking {
            val expected = mutableMapOf<Int, String>()
            listOf(0,0,1,2).forEachIndexed { i, sample ->
                val r = replayVoice(c, VoiceMode.LOCAL, sample, false)
                check(r.source == "X-ASR" && r.text.isNotBlank() && r.error == null && r.fallback == null)
                expected[sample] = r.text
                bundle.putString("local$i", r.metrics() + " · " + r.text)
            }
            val r = replayVoice(c, VoiceMode.HOME, 0, false)
            check(r.source == "X-ASR" && r.text == expected[0] && r.error == null &&
                r.fallback?.endsWith("请配置家庭语音地址和密钥") == true) {
                "Unconfigured home fallback: " + r.metrics()
            }
            bundle.putString("fallback", r.metrics() + " · " + r.text)
            repeat(3) { round ->
                for (index in listOf(0,0,1,2)) {
                    val bytes = c.assets.open("zrm17/sample-$index.pcm").use { it.readBytes() }
                    val recovered = disconnect(c, bytes)
                    check(recovered.source == "X-ASR" && recovered.fallback?.contains("句中断线") == true)
                    check(recovered.bytes == bytes.size && recovered.text == expected[index])
                }
                bundle.putString("replay$round", "PASS all 4 full sentences after disconnect")
            }
            XModel.decoder.submit {
                val rec = XModel.open(c)
                try {
                    for (size in listOf(15358,15360,15362)) {
                        val stream = rec.createStream()
                        try {
                            XModel.decode(rec, stream, ByteArray(size), true) { false }
                            check(!rec.isReady(stream))
                        } finally { stream.release() }
                    }
                } finally { XModel.releaseStream() }
            }.get()
            bundle.putString("tail", "PASS 479.94, 480, 480.06 ms")
        }
    }
}
