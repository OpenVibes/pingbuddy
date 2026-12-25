package com.openvibes.pingbuddy.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext

/** The runs that are on the screen, line by line: from the disk at once, then from the server for as long as somebody looks. Main thread only. */
class Live(private val book: () -> Book?, private val api: () -> Api?, private val now: () -> Long) {
    private val open = MutableStateFlow<Map<Int, Transcript>>(emptyMap())
    val runs: StateFlow<Map<Int, Transcript>> = open

    /** How many places show a run. [kept]: opened as a page, so it stays readable offline. */
    private val looking = mutableMapOf<Int, Int>()
    private val kept = mutableSetOf<Int>()
    private val busy = mutableSetOf<Int>()
    private val again = mutableSetOf<Int>()

    fun look(run: Int, keep: Boolean) {
        looking[run] = (looking[run] ?: 0) + 1
        if (keep) kept += run
    }

    fun leave(run: Int) {
        val n = (looking[run] ?: 1) - 1
        if (n > 0) { looking[run] = n; return }
        looking -= run
        kept -= run
        open.update { it - run }
    }

    fun isLooking(run: Int) = run in looking
    fun reading(run: Int) = run in kept
    val all: Set<Int> get() = looking.keys.toSet()

    fun clear() = open.update { emptyMap() }

    /** Reads what is new of [run]. Calls that come while it reads make it read once more, not once each. */
    @Throws(ApiError::class)
    suspend fun pull(run: Int) {
        if (!isLooking(run)) return
        if (!busy.add(run)) { again += run; return }
        try {
            do {
                again -= run
                read(run)
                if (run in again) delay(PAUSE)
            } while (run in again && isLooking(run))
        } finally {
            busy -= run
        }
    }

    private suspend fun read(run: Int) {
        val book = book() ?: return
        var t = open.value[run] ?: withContext(Dispatchers.IO) { book.transcript(run) }?.also { show(it) }
        val api = api() ?: return
        // The run first: if it ends right after, the next event brings us back.
        val head = api.run(run)
        var events = t?.events.orEmpty()
        var left = t?.left ?: 0
        while (true) {
            val page = api.events(run, events.lastOrNull()?.seq ?: 0)
            val all = events + page.events
            events = all.takeLast(MOST)
            left += all.size - events.size
            t = Transcript(head.run, head.prompt, events, left, now())
            if (page.events.size < 500) break
            show(t)
        }
        show(t!!)
        if (reading(run)) withContext(Dispatchers.IO) { runCatching { book.keep(t) } }
    }

    private fun show(t: Transcript) { if (isLooking(t.run.id)) open.update { it + (t.run.id to t) } }

    private companion object {
        /** Lines kept of one run. A longer one loses its beginning, and says so. */
        const val MOST = 2_000
        const val PAUSE = 700L
    }
}
