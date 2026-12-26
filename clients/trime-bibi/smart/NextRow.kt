// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.smart

import android.content.Context
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import com.osfans.trime.data.theme.ColorManager

/** Only overlays the idle toolbar. Rime candidates and the symbol tab always take priority. */
internal class NextRow(context: Context, val pick: (String) -> Unit,
                       val change: (Associations.Suggestion, Int) -> Unit) : LinearLayout(context) {
    private val list = LinearLayout(context)
    private val scroll = HorizontalScrollView(context)
    private var generation = 0
    private fun dp(i: Int) = (i * resources.displayMetrics.density).toInt()

    init {
        visibility = GONE
        setBackgroundColor(ColorManager.getColor("candidate_background"))
        isClickable = true
        scroll.isHorizontalScrollBarEnabled = false
        scroll.addView(list, LayoutParams(WRAP_CONTENT, MATCH_PARENT))
        addView(scroll, LayoutParams(0, MATCH_PARENT, 1f))
        addView(button("×") { bind(emptyList()) }.apply { contentDescription = "收起联想" }, dp(42), MATCH_PARENT)
    }

    private fun button(label: String, action: () -> Unit) = TextView(context).apply {
        text = label
        gravity = Gravity.CENTER
        textSize = 17f
        setTextColor(ColorManager.getColor("candidate_text_color"))
        setSingleLine()
        setPadding(dp(13), 0, dp(13), 0)
        setOnClickListener { action() }
    }

    fun bind(entries: List<Associations.Suggestion>) {
        val current = ++generation
        list.removeAllViews()
        visibility = if (entries.isEmpty()) View.GONE else View.VISIBLE
        scroll.scrollTo(0, 0)
        entries.forEach { item ->
            val label = if (item.pin) "↑" + item.text else item.text
            list.addView(button(label) {
                if (current == generation) { bind(emptyList()); pick(item.text) }
            }.apply {
                setOnLongClickListener {
                    if (current == generation) {
                        val menu = ++generation
                        list.removeAllViews()
                        scroll.scrollTo(0,0)
                        val toggle = if (item.pin) "取消置顶" to 0 else "置顶" to Associations.PIN
                        for ((name, code) in listOf(toggle, "删除" to Associations.FORGET, "不再推荐" to Associations.HIDE, "返回" to 2)) {
                            list.addView(button(name) {
                                if (menu == generation) {
                                    if (code == 2) bind(entries) else change(item, code)
                                }
                            }.apply { textSize = 14f }, WRAP_CONTENT, MATCH_PARENT)
                        }
                    }
                    true
                }
            }, WRAP_CONTENT, MATCH_PARENT)
        }
    }
}
