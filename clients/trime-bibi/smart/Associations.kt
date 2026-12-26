// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.smart

import android.content.Context
import android.util.AtomicFile
import com.osfans.trime.util.appContext
import com.osfans.trime.worker.CloudSync
import org.json.JSONArray
import java.io.File
import java.util.concurrent.Executors

internal data class Link(val left: String, val right: String, val hits: Int, val day: Int,
                         val state: Int = 0, val changed: Long = 0) {
    val key get() = left to right
    fun combine(other: Link): Link {
        val newest = if (changed > other.changed || (changed == other.changed && state < other.state)) this else other
        return newest.copy(hits = (hits + other.hits).coerceAtMost(1000000), day = maxOf(day, other.day))
    }
}

internal class Associations(private val context: Context, name: String = "word-links-v1") {
    companion object {
        const val FORGET = -2
        const val HIDE = -1
        const val PIN = 1
        const val SYNC = "sync-word-links-v1"
        private const val LIMIT = 1500
        private val word = Regex("[㐀-鿿]{1,4}")
        val instance by lazy { Associations(appContext) }
        @Volatile var preferred = emptyList<String>()
        private val seed = mapOf(
            "我" to "想 要 觉得 知道", "我想" to "去 要 问 看看", "想" to "去 要 说",
            "去" to "哪里 吃饭 看看", "下班" to "回家 吃饭 以后", "回" to "家 公司 去",
            "今天" to "晚上 下午 天气", "明天" to "早上 下午 见", "晚上" to "好 吃饭 见",
            "周末" to "去 爬山 有空", "准备" to "去 好 出发", "一起" to "去 吃饭 看看",
            "工作" to "时间 人员 证", "火车" to "站 票", "银行" to "卡 账户 办理",
            "社会" to "主义 发展 保障", "谢谢" to "你 大家 老师", "你好" to "请问 啊",
            "我们" to "一起 去 的", "可以" to "了 吗 的", "没有" to "问题 关系 时间",
            "已经" to "完成 到了 开始", "现在" to "可以 开始 就", "等" to "一下 我 到",
            "有" to "什么 时间 一个", "输入" to "法 框 文字", "输入法" to "设置 词库 同步",
            "云" to "词库 同步 服务器", "手机" to "端 号码 输入法", "语音" to "输入 识别 消息",
            "开会" to "时间 地点 之前", "到" to "了 家 公司", "到家" to "了 以后",
            "帮我" to "看一下 查一下 打开", "怎么" to "办 样 用", "好的" to "谢谢 没问题",
            "是不是" to "可以 有 已经", "直接" to "输入 安装 打开", "非常" to "好 感谢 喜欢",
        ).mapValues { it.value.split(" ") }
        private val commonWords = seed.keys + seed.values.flatten()
        private val io = Executors.newSingleThreadExecutor()
        private fun encode(rows: Collection<Link>) = JSONArray().apply {
            rows.forEach { v -> put(JSONArray().put(v.left).put(v.right).put(v.hits)
                .put(v.day).put(v.state).put(v.changed)) }
        }
        private fun decode(a: JSONArray): Map<Pair<String, String>, Link> {
            require(a.length() <= LIMIT)
            return (0 until a.length()).map {
                val r = a.getJSONArray(it)
                val link = Link(r.getString(0), r.getString(1), r.getInt(2), r.getInt(3), r.getInt(4), r.getLong(5))
                require(word.matches(link.left) && word.matches(link.right) &&
                    link.hits in 0..1000000 && link.day in 0..100000 && link.state in -2..1 && link.changed >= 0)
                link
            }.associateBy { it.key }
        }
    }

    private val file = AtomicFile(File(context.noBackupFilesDir, name))
    private val settings = context.getSharedPreferences(name, Context.MODE_PRIVATE)
    var enabled: Boolean
        get() = settings.getBoolean("learn", true)
        set(value) {
            settings.edit().putBoolean("learn", value).apply()
            if (!value) preferred = emptyList()
        }
    private val local = mutableMapOf<Pair<String,String>, Link>()
    private var remote = emptyMap<Pair<String,String>, Link>()
    private var scope = ""
    @Volatile private var words: Set<String> = emptySet()
    private var revision = 0L
    private val day get() = (System.currentTimeMillis() / 86400000L).toInt()
    private val byPrefix = mutableMapOf<String, MutableList<Link>>()

    init {
        val saved = runCatching { JSONArray(String(file.readFully(), Charsets.UTF_8)) }.getOrNull()
        if (saved != null) runCatching {
            local.putAll(decode(saved.getJSONArray(0)))
            if (CloudSync.prefs(context).getBoolean(SYNC, false) &&
                CloudSync.profile(context)?.scope == saved.getString(1)) {
                scope = saved.getString(1)
                remote = decode(saved.getJSONArray(2))
            }
        }
        rebuild()
        io.execute {
            words = runCatching {
                context.assets.open("zrm17/segments.txt").bufferedReader().useLines { it.toSet() }
            }.getOrDefault(emptySet())
        }
    }

    private fun rebuild() {
        byPrefix.clear()
        val all = local.toMutableMap()
        if (scope.isNotBlank()) {
            for ((k, r) in remote) all[k] = all[k]?.combine(r) ?: r
        }
        all.values.forEach { byPrefix.getOrPut(it.left) { mutableListOf() }.add(it) }
    }

    private fun save() {
        val id = ++revision
        io.execute {
            val state = synchronized(this) {
                if (revision != id) return@execute
                Triple(local.values.toList(), scope, remote.values.toList())
            }
            val bytes = JSONArray().put(encode(state.first)).put(state.second)
                .put(encode(state.third)).toString().toByteArray()
            val out = runCatching { file.startWrite() }.getOrNull() ?: return@execute
            try { out.write(bytes); file.finishWrite(out) }
            catch (_: java.io.IOException) { file.failWrite(out) }
        }
    }

    @Synchronized fun export(): JSONArray =
        encode(local.values.filter { it.hits >= 2 || it.state != 0 || it.changed > 0 })
    @Synchronized fun replacePeers(profile: String, peers: JSONArray) {
        if (!CloudSync.prefs(context).getBoolean(SYNC, false) ||
            CloudSync.profile(context)?.scope != profile) return
        remote = decode(peers)
        scope = profile
        rebuild()
        save()
    }
    @Synchronized fun disconnect() {
        remote = emptyMap()
        scope = ""
        preferred = emptyList()
        rebuild()
        save()
    }
    @Synchronized fun emptyLocal() {
        local.clear()
        disconnect()
    }

    @Synchronized fun edit(left: String, right: String, state: Int) {
        if (!word.matches(left) || !word.matches(right)) return
        val key = left to right
        val count = if (state < 0) 0 else local[key]?.hits ?: 0
        local[key] = Link(left, right, count, day, state, System.currentTimeMillis())
        trim()
    }

    private fun trim() {
        if (local.size > LIMIT) {
            val excess = local.values.sortedWith(compareBy<Link> { it.state != 0 }
                .thenBy { it.day }.thenBy { it.hits }.thenBy { it.changed }).take(local.size - LIMIT)
            excess.forEach { local.remove(it.key) }
        }
        rebuild()
        save()
    }

    @Synchronized fun record(pairs: List<Pair<String, String>>) {
        if (!enabled || pairs.isEmpty()) return
        for ((left, right) in pairs) {
            if (!word.matches(left) || !word.matches(right)) continue
            val key = left to right
            val prev = local[key] ?: Link(left, right, 0, day)
            val current = byPrefix[left]?.find { it.right == right }
            if (current?.state == HIDE) continue
            val restart = current?.state == FORGET
            val hits = if (restart && (prev.state != FORGET || prev.changed != current?.changed)) 1 else (prev.hits + 1).coerceAtMost(1000000)
            local[key] = if (restart) Link(left, right, hits, day, if (hits >= 2) 0 else FORGET,
                if (hits >= 2) System.currentTimeMillis() else current!!.changed)
            else prev.copy(hits = hits, day = day)
        }
        trim()
    }

    // Split a confirmed phrase into short words without querying the editor.
    fun segment(text: String): List<String> {
        val result = mutableListOf<String>()
        var i = 0
        val dict = words
        while (i < text.length) {
            var end = minOf(i + 4, text.length)
            while (end > i + 1) {
                val part = text.substring(i, end)
                if (part in commonWords || (part in dict &&
                        !(part.length == 4 && part.take(2) in dict && part.takeLast(2) in dict))) break
                end--
            }
            result.add(text.substring(i, end))
            i = end
        }
        return result
    }

    data class Suggestion(val left: String, val text: String, val score: Double, val pin: Boolean)
    @Synchronized fun suggest(tail: String, learnedOnly: Boolean = false): List<Suggestion> {
        if (!enabled || tail.isEmpty()) return emptyList()
        val items = mutableMapOf<String, Suggestion>()
        val suppressed = mutableSetOf<String>()
        val today = day
        for (length in minOf(tail.length, 4) downTo 1) {
            val left = tail.takeLast(length)
            for (link in byPrefix[left].orEmpty()) {
                if (link.state < 0) { suppressed.add(link.right); continue }
                if (link.right in suppressed || (link.hits < 2 && link.state != PIN)) continue
                val score = 10.0 * length + minOf(link.hits, 100) * 30.0 / (30 + (today - link.day).coerceAtLeast(0))
                if (learnedOnly && score - 10 * length < 1.25 && link.state != PIN) continue
                items.putIfAbsent(link.right, Suggestion(left, link.right, score, link.state == PIN))
            }
            if (!learnedOnly) seed[left]?.forEachIndexed { i, next ->
                if (next !in suppressed) items.putIfAbsent(next, Suggestion(left, next, length * 2.0 - i, false))
            }
        }
        return items.values.sortedWith(compareByDescending<Suggestion> { it.pin }.thenByDescending { it.score }).take(5)
    }
}
