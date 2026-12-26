// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.link

import android.content.Context
import com.osfans.trime.util.appContext
import java.net.URI
import android.net.ConnectivityManager
import android.os.Build
import android.os.SystemClock
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import okio.ByteString.Companion.toByteString
import okhttp3.OkHttpClient
import okhttp3.ConnectionPool
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.io.File
import java.security.KeyStore
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

internal object VoiceKey {
    private const val ALIAS = "zrm17-voice-v1"
    private const val STORE = "AndroidKeyStore"
    private fun file(c: Context) = AtomicFile(File(c.noBackupFilesDir, "voice-key.v1"))
    private const val ORIGIN = "voice.home.origin"
    private fun prefs(c: Context) = c.getSharedPreferences("voice-server", Context.MODE_PRIVATE)
    fun origin(c: Context): String? = prefs(c).getString(ORIGIN, null)?.let {
        runCatching { normalize(it) }.getOrNull()
    }
    fun normalize(value: String): String {
        val input = value.trim()
        require(input.length in 1..300)
        val uri = URI.create(input)
        require(uri.scheme.equals("https", true) && !uri.host.isNullOrEmpty() &&
            uri.rawUserInfo == null && uri.rawQuery == null && uri.rawFragment == null &&
            uri.rawPath in listOf("", "/") && !uri.rawAuthority.endsWith(":") &&
            (uri.port == -1 || uri.port in 1..65535))
        return "https://" + uri.host.lowercase(java.util.Locale.ROOT) +
            if (uri.port in listOf(-1, 443)) "" else ":" + uri.port
    }
    fun exists(c: Context) = file(c).baseFile.isFile && origin(c) != null
    private fun key(create: Boolean): SecretKey {
        check(Build.VERSION.SDK_INT >= 23)
        val store = KeyStore.getInstance(STORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        check(create)
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).apply {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        }.generateKey()
    }

    @Synchronized fun save(c: Context, address: String, input: String) {
        val origin = normalize(address)
        val raw = input.trim().replaceFirst(Regex("(?i)^Bearer\\s+"), "")
        require(raw.matches(Regex("[a-zA-Z0-9._~-]{32,128}")))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(true))
        check(cipher.iv.size == 12)
        // Bind the credential to the selected origin. A changed preference or an
        // unbound legacy key must never send a bearer token to a different service.
        val encrypted = cipher.iv + cipher.doFinal("$origin\n$raw".toByteArray())
        val f = file(c)
        val out = f.startWrite()
        try {
            out.write(encrypted)
            f.finishWrite(out)
            prefs(c).edit().putString(ORIGIN, origin).apply()
        } catch (e: Exception) {
            f.failWrite(out)
            throw e
        }
    }

    @Synchronized fun clear(c: Context) {
        file(c).delete()
        prefs(c).edit().remove(ORIGIN).apply()
        if (Build.VERSION.SDK_INT >= 23) KeyStore.getInstance(STORE).apply { load(null); deleteEntry(ALIAS) }
    }

    @Synchronized fun read(c: Context, origin: String): String {
        val data = file(c).readFully()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(false), GCMParameterSpec(128, data, 0, 12))
        val record = String(cipher.doFinal(data, 12, data.size - 12), Charsets.UTF_8)
        check(record.startsWith("$origin\n"))
        return record.substringAfter('\n')
    }
}

/** One parser per connection. Only provisional text is incremental. */
internal class RealtimeMessages(private val events: EngineEvents) {
    private val items = linkedMapOf<String, StringBuilder>()
    private var ready = false
    var revisable = false
        private set
    fun accept(message: String) {
        try {
            val json = JSONObject(message)
            when (json.getString("type")) {
                "session.updated" -> {
                    check(!ready)
                    revisable = json.optJSONObject("session")?.optString("zrm17_preview") == "revisable-v1"
                    ready = true
                    events.ready()
                }
                "conversation.item.input_audio_transcription.delta" -> {
                    check(ready)
                    items.getOrPut(json.getString("item_id")) { StringBuilder() }.append(json.getString("delta"))
                    events.preview(items.values.joinToString(""))
                }
                "conversation.item.input_audio_transcription.preview" -> {
                    check(ready && revisable)
                    val draft = json.getString("transcript")
                    check(draft.isNotBlank())
                    items[json.getString("item_id")] = StringBuilder(draft)
                    events.preview(items.values.joinToString(""))
                }
                "conversation.item.input_audio_transcription.completed" -> {
                    check(ready && !json.isNull("transcript"))
                    events.finalResult(json.getString("transcript"))
                }
                "input_audio_buffer.committed" -> Unit
                else -> events.failed("语音协议错误")
            }
        } catch (_: Exception) { events.failed("语音响应格式错误") }
    }
}

internal class QwenRealtime(
    private val context: Context, private val events: EngineEvents, private val simulate: Boolean,
) : SpeechEngine, WebSocketListener() {
    @Suppress("DEPRECATION")
    private fun credential(origin: String): String? = when {
        !VoiceKey.exists(context) -> { events.failed("未配置家庭语音地址和密钥"); null }
        runCatching {
            (context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager)
                .activeNetworkInfo?.isConnected == false
        }.getOrDefault(false) -> { events.failed("网络不可用"); null }
        else -> VoiceKey.read(context, origin)
    }
    companion object {
        private const val PATH = "/rime-voice/v1/realtime?intent=transcription"
        const val UPDATE = """{"type":"session.update","session":{"type":"transcription","zrm17_preview":"revisable-v1","audio":{"input":{"format":{"type":"audio/pcm","rate":16000},"transcription":{"model":"Qwen3-ASR-1.7B"},"turn_detection":{"type":"server_vad","threshold":0.5,"silence_duration_ms":500}}}}}"""
        private val io = Executors.newCachedThreadPool()
        // OkHttp upgrades WebSockets over HTTP/1.1. A warmed HTTP/2 connection
        // would never be eligible. A stale idle socket may be retried before upgrade.
        internal val client by lazy {
            OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
                .protocols(listOf(Protocol.HTTP_1_1))
                .connectionPool(ConnectionPool(1, 20, TimeUnit.SECONDS))
                .connectTimeout(3, TimeUnit.SECONDS)
                .pingInterval(10, TimeUnit.SECONDS).build()
        }
        internal fun warmRequest(origin: String): Request =
            Request.Builder().url(VoiceKey.normalize(origin) + "/").head().build()
        private var nextWarm = 0L
        @Synchronized fun preconnect(benchmark: Boolean = false) {
            val origin = VoiceKey.origin(appContext) ?: return
            val now = SystemClock.elapsedRealtime()
            if (!benchmark && now < nextWarm) return
            nextWarm = now + 20000
            io.execute {
                // A 404 from the public root is expected. Do not authenticate,
                // upgrade, record, send editor data or occupy the sole ASR slot.
                runCatching {
                    val call = client.newCall(warmRequest(origin))
                    call.timeout().timeout(2, TimeUnit.SECONDS)
                    call.execute().close()
                }
            }
        }
    }
    private val messages = RealtimeMessages(events)
    val revisable get() = messages.revisable
    private val closed = AtomicBoolean()
    @Volatile private var ws: WebSocket? = null
    private var bytes = 0

    override fun start() {
        io.execute {
            if (closed.get()) return@execute
            val origin = VoiceKey.origin(context)
            if (origin == null) {
                events.failed("请配置家庭语音地址和密钥")
                return@execute
            }
            val key = runCatching { credential(origin) }.getOrElse {
                events.failed("密钥不可用，请重新录入")
                null
            } ?: return@execute
            try {
                val request = Request.Builder().url(origin + PATH).header("Authorization", "Bearer $key").build()
                if (closed.get()) return@execute
                val socket = client.newWebSocket(request, this)
                ws = socket
                if (closed.get()) socket.cancel()
            } catch (_: Exception) { events.failed("连接家庭服务失败") }
        }
    }

    override fun onOpen(webSocket: WebSocket, response: Response) {
        ws = webSocket
        if (closed.get()) webSocket.cancel()
        else if (!webSocket.send(UPDATE)) events.failed("握手失败")
    }

    override fun onMessage(webSocket: WebSocket, text: String) {
        if (!closed.get()) messages.accept(text)
    }

    override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
        if (closed.get()) return
        events.failed(when (val code = response?.code) {
            401, 403 -> "认证失败（$code），请检查家庭密钥"
            503 -> "家庭服务忙（503）"
            null -> when (t) {
                is java.net.UnknownHostException -> "家庭域名解析失败"
                is javax.net.ssl.SSLException -> "TLS 证书或连接失败"
                else -> "家庭连接中断"
            }
            else -> "家庭服务错误（$code）"
        })
    }
    override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
        if (!closed.get()) events.failed("家庭连接提前关闭")
    }

    private fun send(text: String) {
        if (!closed.get() && ws?.send(text) != true) events.failed("发送失败")
    }
    override fun push(frame: ByteArray) {
        bytes += frame.size
        if (simulate && bytes >= 32000) {
            if (bytes - frame.size < 32000) events.failed("测速模拟断线")
            return
        }
        val encoded = frame.toByteString().base64()
        send("""{"type":"input_audio_buffer.append","audio":"$encoded"}""")
    }
    override fun finish() = send("""{"type":"input_audio_buffer.commit"}""")
    override fun close(cancel: Boolean) {
        if (!closed.compareAndSet(false, true)) return
        ws?.let {
            if (cancel) it.send("""{"type":"input_audio_buffer.clear"}""")
            if (!it.close(1000, null)) it.cancel()
        }
    }
}
