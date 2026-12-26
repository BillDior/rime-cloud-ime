// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.link

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.text.method.PasswordTransformationMethod
import android.view.View
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.preference.PreferenceManager
import kotlinx.coroutines.*
import java.io.IOException

internal object VoicePrefs {
    const val KEY = "zrm.voice.mode"
    private fun prefs(c: Context) = PreferenceManager.getDefaultSharedPreferences(c)
    fun mode(c: Context): VoiceMode {
        val p = prefs(c)
        p.getString(KEY, null)?.let { saved -> VoiceMode.values().find { it.name == saved }?.let { return it } }
        @Suppress("DEPRECATION")
        val pkg = c.packageManager.getPackageInfo(c.packageName, 0)
        val first = if (pkg.firstInstallTime == pkg.lastUpdateTime) VoiceMode.LOCAL else VoiceMode.COMPAT
        set(c, first)
        return first
    }
    fun independent(c: Context) = mode(c) != VoiceMode.COMPAT
    fun set(c: Context, mode: VoiceMode) { prefs(c).edit().putString(KEY, mode.name).apply() }
    fun record(c: Context, result: VoiceResult) {
        val line = result.error ?: result.metrics()
        prefs(c).edit().putString("voice.last", line).apply()
    }
    fun last(c: Context) = prefs(c).getString("voice.last", "尚未听写")
    fun checked(c: Context) = VoiceKey.exists(c) && prefs(c).getBoolean("voice.home.checked", false)
    fun checked(c: Context, ok: Boolean) { prefs(c).edit().putBoolean("voice.home.checked", ok).apply() }
    fun warm(c: Context) = prefs(c).getBoolean("voice.home.preconnect", true)
    fun warm(c: Context, enabled: Boolean) { prefs(c).edit().putBoolean("voice.home.preconnect", enabled).apply() }
}

/** Exercises the same actor and engines as the IME, without touching the microphone. */
internal suspend fun replayVoice(c: Context, mode: VoiceMode, sample: Int, simulate: Boolean): VoiceResult {
    val pcm = withContext(Dispatchers.IO) { c.assets.open("zrm17/sample-$sample.pcm").use { it.readBytes() } }
    val deferred = CompletableDeferred<VoiceResult>()
    val session = VoiceSession.production(c, mode, object : VoiceEvents {
        override fun done(result: VoiceResult) { deferred.complete(result) }
    }, simulate)
    try {
        session.start()
        val start = android.os.SystemClock.elapsedRealtime()
        var i = 0
        while (i < pcm.size && !deferred.isCompleted) {
            val end = minOf(i + 640, pcm.size)
            delay((start + end / 32 - android.os.SystemClock.elapsedRealtime()).coerceAtLeast(0))
            session.audio(pcm.copyOfRange(i, end))
            i = end
        }
        session.stop()
        return deferred.await()
    } finally { session.cancel() }
}

class VoiceSettingsActivity : Activity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var panel: LinearLayout
    private lateinit var state: TextView
    private lateinit var status: TextView
    private lateinit var progress: TextView
    private lateinit var output: TextView
    private val actions = mutableListOf<Button>()
    private val choices = mutableMapOf<VoiceMode, Button>()
    private lateinit var cancel: Button
    private var task: Job? = null
    private var measuring = false
    private val pad get() = (18 * resources.displayMetrics.density).toInt()

    private fun label(value: String, title: Boolean = false): TextView =
        TextView(this).apply {
            text = value
            textSize = if (title) 19f else 15f
            if (title) setTypeface(typeface, Typeface.BOLD)
            setLineSpacing(0f, 1.14f)
            setPadding(0, if (title) pad else pad / 4, 0, pad / 3)
            panel.addView(this)
        }

    private fun button(value: String, click: () -> Unit): Button = Button(this).apply {
        text = value
        isAllCaps = false
        setOnClickListener { click() }
        panel.addView(this)
        actions.add(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad * 2)
            if (Build.VERSION.SDK_INT >= 35) setOnApplyWindowInsetsListener { view, insets ->
                val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars())
                view.setPadding(pad, pad + bars.top, pad, pad * 2 + bars.bottom)
                insets
            }
        }
        setContentView(ScrollView(this).apply { addView(panel) })
        label("语音输入", true).textSize = 25f
        state = label("")
        label("长按空格开始，松手定稿。每句最多 45 秒。独立模式不调用「说点啥」，也不与它同步剪贴板。")
        VoiceMode.values().forEach { mode ->
            choices[mode] = button(mode.label) {
                if (mode == VoiceMode.HOME && !(VoiceKey.exists(this) && XModel.installed(this) && VoicePrefs.checked(this))) {
                    report("请先导入离线模型、保存密钥，再完成家庭连接自检。")
                } else {
                    VoicePrefs.set(this, mode)
                    refresh()
                    report("已选择 ${mode.label}")
                }
            }
        }
        status = label("")
        label("家庭 Qwen", true)
        panel.addView(CheckBox(this).apply {
            text = "家庭模式下，键盘弹出时预连接（不录音、不发密钥）"
            isChecked = VoicePrefs.warm(this@VoiceSettingsActivity)
            setOnCheckedChangeListener { _, on -> VoicePrefs.warm(this@VoiceSettingsActivity, on) }
        })
        label("仅填写你信任的语音服务地址。接收方可见音频、密钥和文字。家庭模式断线时会用本地模型重听整句。")
        button("设置家庭语音地址和密钥") { keyDialog() }
        button("家庭连接自检 · 发送一段合成语音") { test(VoiceMode.HOME, false, true) }
        button("清除本机密钥") {
            AlertDialog.Builder(this).setMessage("清除后家庭模式将改用本地识别。")
                .setNegativeButton("取消", null).setPositiveButton("清除") { _, _ ->
                    work { withContext(Dispatchers.IO) { VoiceKey.clear(this@VoiceSettingsActivity) }
                        VoicePrefs.checked(this, false)
                        report("密钥已清除") }
                }.show()
        }
        label("离线 X-ASR", true)
        label("选择下载目录中的中英 480 ms 原始 ZIP，无需解压。导入需要约 1.3 GB 可用空间。模型只存放在同文的私有目录。")
        button("从手机导入模型 ZIP") {
            val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
            runCatching { startActivityForResult(intent, 23) }.onFailure { report("无法打开系统文件选择器") }
        }
        label("语音测速", true)
        label("不录音。连续播放 4 段合成样例，首句重复一次。模拟断线会向家庭服务发送约一秒样例，再从头交给本地。")
        button("测试当前模式") {
            val mode = VoicePrefs.mode(this)
            if (mode == VoiceMode.COMPAT) startActivity(Intent(this, SpeechBenchmarkActivity::class.java))
            else test(mode, false, false)
        }
        button("仅测本地 · 不联网") { test(VoiceMode.LOCAL, false, false) }
        button("家庭模式模拟断线") { test(VoiceMode.HOME, true, false) }
        progress = label("")
        cancel = button("停止测试") { task?.cancel() }.also { actions.remove(it); it.visibility = View.GONE }
        output = label("")
        refresh()
    }

    private fun refresh() {
        val mode = VoicePrefs.mode(this)
        choices.forEach { (m, btn) -> btn.text = if (mode == m) "✓  ${m.label}" else m.label }
        state.text = "当前模式  ${mode.label}\n" +
            (if (XModel.installed(this)) "本地模型已就绪" else "离线兜底未就绪") +
            (if (!VoiceKey.exists(this)) " · 未录入密钥" else if (VoicePrefs.checked(this)) " · 家庭自检通过" else " · 家庭待自检") +
            "\n上次听写  ${VoicePrefs.last(this)}"
    }
    private fun report(msg: String) {
        status.text = msg
        android.widget.Toast.makeText(this, msg, android.widget.Toast.LENGTH_SHORT).show()
    }
    private fun work(action: suspend () -> Unit) {
        if (task?.isActive == true) return
        task = scope.launch {
            actions.forEach { it.isEnabled = false }
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            try { action() }
            catch (_: CancellationException) { progress.text = "已停止" }
            catch (e: IllegalArgumentException) { report("输入格式或 ZIP 校验失败，请核对密钥或原始模型包") }
            catch (_: Exception) { report("操作未完成，请检查空间、文件和设备支持。已安装模型保留。") }
            finally {
                if (!isDestroyed) {
                    refresh()
                    cancel.visibility = View.GONE
                    actions.forEach { it.isEnabled = true }
                    window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                }
                measuring = false
            }
        }
    }

    private fun keyDialog() {
        if (Build.VERSION.SDK_INT < 23) return report("家庭密钥需要 Android 6 及以上版本")
        val field = EditText(this).apply {
            hint = "只填原始 API Key"
            isSingleLine = true
            isSaveEnabled = false
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            transformationMethod = PasswordTransformationMethod.getInstance()
            imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING or EditorInfo.IME_FLAG_NO_EXTRACT_UI
            if (Build.VERSION.SDK_INT >= 26) importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            if (Build.VERSION.SDK_INT >= 29) importantForContentCapture = View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS
        }
        val address = EditText(this).apply {
            hint = "https://voice.example.com"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            isSingleLine = true
            isSaveEnabled = false
            imeOptions = EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
            setText(VoiceKey.origin(this@VoiceSettingsActivity).orEmpty())
        }
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad / 2, pad, 0)
            addView(address)
            addView(field)
        }
        val dialog = AlertDialog.Builder(this).setTitle("家庭语音地址和密钥")
            .setMessage("请核实 HTTPS 服务器地址，只填域名和可选端口。请勿使用词库服务器地址。").setView(form)
            .setNegativeButton("取消", null).setPositiveButton("加密保存") { _, _ ->
                val value = field.text.toString()
                field.text.clear()
                work {
                    val origin = runCatching { VoiceKey.normalize(address.text.toString()) }.getOrNull()
                        ?: return@work report("请输入有效的 HTTPS 地址，不含路径和参数")
                    withContext(Dispatchers.IO) { VoiceKey.save(this@VoiceSettingsActivity, origin, value) }
                    VoicePrefs.checked(this, false)
                    if (VoicePrefs.mode(this) == VoiceMode.HOME) VoicePrefs.set(this, VoiceMode.LOCAL)
                    report("已保存，请运行家庭连接自检")
                }
            }.create()
        dialog.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        dialog.setOnDismissListener { field.text.clear() }
        dialog.show()
    }

    @Deprecated("System document picker")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 23 || resultCode != RESULT_OK) return
        val uri = data?.data ?: return
        if (uri.scheme != "content") return
        work {
            status.text = "正在校验、解压和试跑，请稍候…"
            withContext(Dispatchers.IO) {
                val job = coroutineContext.job
                val stream = contentResolver.openInputStream(uri) ?: throw IOException()
                stream.use { XModel.install(applicationContext, it) { !job.isActive } }
            }
            report("本地模型已通过样例自检")
        }
    }

    private fun test(mode: VoiceMode, simulate: Boolean, check: Boolean) = work {
        measuring = true
        cancel.visibility = View.VISIBLE
        output.text = ""
        val list = if (check) listOf(0) else listOf(0, 0, 1, 2)
        for ((n, index) in list.withIndex()) {
            val warmTrial = !check && !simulate && mode == VoiceMode.HOME && n == 1 && VoicePrefs.warm(this@VoiceSettingsActivity)
            if (warmTrial) {
                progress.text = "准备预连接对照…"
                QwenRealtime.preconnect(benchmark = true)
                delay(1200)
            }
            progress.text = "${mode.label} · ${n + 1}/${list.size}"
            val result = replayVoice(this, mode, index, simulate)
            val label = if (warmTrial) "预连接尝试 · " else ""
            output.append("${n+1}  $label${result.metrics()}\n${result.error ?: result.text}\n\n")
            if (check) {
                val ok = result.source == "Qwen" && !result.recoveredPreview &&
                    result.error == null && result.text.isNotBlank()
                VoicePrefs.checked(this, ok)
                report(if (ok) "家庭自检通过，请选择家庭优先" else result.fallback ?: result.error ?: "家庭自检失败")
            }
            if (result.error != null) break
            delay(350)
        }
        progress.text = "测试结束"
    }

    override fun onStop() {
        if (measuring) task?.cancel()
        super.onStop()
    }
    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }
}
