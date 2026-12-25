package com.openvibes.pingbuddy.data

import com.openvibes.pingbuddy.logic.Acts
import com.openvibes.pingbuddy.logic.Item
import com.openvibes.pingbuddy.logic.News
import java.io.IOException
import java.time.Instant
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** Sends what waits, in the order it was made, then fetches a new copy and works out what its owner has to hear. */
class Sync(private val book: () -> Book?, private val api: () -> Api?, private val now: () -> Instant, private val tell: Teller) {
    /** What comes out of a sync. Called on the sync's own thread. */
    interface Teller {
        /** The server has [row]; [run] is what it made. */
        fun sent(row: Row, run: Run?) {}
        fun refused(row: Row, why: String) {}
        /** Too long ago to start by itself. */
        fun old(row: Row) {}
        suspend fun news(items: List<Item>, copy: Copy) {}
    }

    private val one = Mutex()

    @Throws(IOException::class)
    suspend fun run() = one.withLock {
        val api = api() ?: return@withLock
        val book = book() ?: return@withLock
        // A server that is unwell for one row may still have a new copy; without an answer there is no point in asking.
        val stuck = send(api, book)
        if (stuck != null && (stuck.status == 0 || stuck.signedOut)) throw stuck
        fetch(api, book)
        if (stuck != null) throw stuck
    }

    /** Rows that waited too long are put aside, also when nothing can be sent. */
    fun putAside() {
        val book = book() ?: return
        // One that has gone out may have arrived. Only the server can tell, so it stays until there is an answer.
        book.waiting.value.filter { !it.tried && it.isOld(now()) }.forEach { r -> book.ask(r.op)?.let(tell::old) }
    }

    private suspend fun send(api: Api, book: Book): ApiError? {
        while (true) {
            var row = book.next() ?: return null
            try {
                if (row.tried) {
                    val was = look(api, row)
                    if (was != null) {
                        book.update(row.copy(sent = true))
                        tell.sent(row, was.takeIf { it.id != row.target || Acts.makesRun(row.what) })
                        continue
                    }
                }
                if (row.isOld(now())) {
                    book.ask(row.op)?.let(tell::old)
                    continue
                }
                if (Acts.makesRun(row.what)) row = Acts.mark(row, candidates(api, row))
                row = row.copy(tried = true)
                book.update(row)
                val (method, path, body) = Acts.request(row)
                val made = api.send(method, path, body)
                book.update(row.copy(sent = true))
                tell.sent(row, made.takeIf { Acts.makesRun(row.what) || row.what == What.Answer })
            } catch (e: ApiError) {
                if (e.passing) return e
                // Stopping what has ended by itself is no news.
                val why = if (row.what == What.Stop && e.status == 409) null else e.message.orEmpty()
                book.drop(row.op, why)
                if (why != null) tell.refused(row, why)
            }
        }
    }

    /** The answer to an earlier send got lost. Did it arrive? Gives the run that shows it. */
    private suspend fun look(api: Api, row: Row): Run? = when {
        row.what == What.Answer -> api.run(row.target).run.takeIf { it.reply == row.text }
        Acts.makesRun(row.what) -> Acts.arrived(row, candidates(api, row))
        // Pausing or stopping twice does no harm.
        else -> null
    }

    private suspend fun candidates(api: Api, row: Row): List<Run> {
        val about = if (row.what in setOf(What.FollowUp, What.Continue, What.Retry)) api.run(row.target).run else null
        return api.runs(Acts.lookAt(row, about?.taskId, about?.agentId)).runs
    }

    private suspend fun fetch(api: Api, book: Book) = coroutineScope {
        val included = book.sentNow()
        val today = async { api.today() }
        val tasks = async { api.tasks() }
        val agents = async { api.agents() }
        // `/today` leaves out what still waits for a runner, and then "Run now" would seem to have done nothing.
        val queued = async { api.runs(mapOf("status" to "queued", "limit" to 50)).runs }
        val copy = Copy(now().toEpochMilli(), today.await().let { t -> t.copy(running = (t.running + queued.await().sortedBy { it.id }).distinctBy { it.id }) }, tasks.await(), agents.await())
        val told = book.told
        val more = mutableListOf<Run>()
        if (News.needsMore(told, copy)) {
            var before: Int? = null
            for (n in 1..PAGES) {
                val page = api.runs(mapOf("status" to "done,failed,timeout,limited", "limit" to 100, "before" to before))
                more += page.runs
                before = page.runs.lastOrNull()?.id
                if (!page.hasMore || News.farEnough(told, page.runs)) break
            }
        }
        val (items, then) = News.since(told, copy, more)
        book.replace(copy, included)
        // Told first, written down after: cut off in between, a question comes again (as the same notification) but is never lost.
        tell.news(items, book.view.value)
        if (then != told) book.told = then
    }

    private companion object { const val PAGES = 5 }
}
