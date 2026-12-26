// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.smart

import android.os.Handler
import android.os.Looper

/** One editor only. Store pairs after the correction window, not keystrokes. */
internal class WordSession(private val model: Associations, private val show: (List<Associations.Suggestion>) -> Unit) {
    private val handler = Handler(Looper.getMainLooper())
    private var tail = ""
    private var pending = emptyList<Pair<String, String>>()
    private val accept = Runnable { flush() }

    fun flush() {
        handler.removeCallbacks(accept)
        if (pending.isNotEmpty()) model.record(pending)
        pending = emptyList()
    }

    fun clear() {
        handler.removeCallbacks(accept)
        pending = emptyList()
        tail = ""
        Associations.preferred = emptyList()
        show(emptyList())
    }

    fun commit(text: String) {
        if (!model.enabled) return clear()
        flush()
        val learned = mutableListOf<Pair<String, String>>()
        // Non-Han text, including punctuation, is always a hard boundary.
        if (text.isEmpty() || text.length > 160) return clear()
        val runs = Regex("[㐀-鿿]+").findAll(text)
        var previous = 0
        for (run in runs) {
            if (run.range.first != previous) tail = ""
            for (word in model.segment(run.value)) {
                if (tail.isNotEmpty()) {
                    val left = model.segment(tail).last()
                    if (left != word) learned.add(left to word)
                }
                tail = (tail + word).takeLast(4)
            }
            previous = run.range.last + 1
        }
        if (previous != text.length) tail = ""
        pending = learned.distinct()
        handler.postDelayed(accept, 1500L)
        refresh()
    }

    private fun refresh() {
        Associations.preferred = model.suggest(tail, true).map { it.text }
        show(model.suggest(tail))
    }

    fun change(item: Associations.Suggestion, state: Int) {
        if (!tail.endsWith(item.left)) return
        flush()
        model.edit(item.left, item.text, state)
        refresh()
    }
}
