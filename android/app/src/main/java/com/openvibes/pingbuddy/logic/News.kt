package com.openvibes.pingbuddy.logic

import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Task
import kotlinx.serialization.Serializable

/** How far this phone has told its owner. [until] is the server's own clock; [runs] were told or looked at already. */
@Serializable data class Told(val until: String = "", val runs: List<Int> = emptyList())

enum class Kind { Needs, Failed, Finished }

data class Item(val kind: Kind, val run: Run)

/** What is worth a notification. The server has no feed of its own, so it is worked out from the runs that finished since the last look. */
object News {
    /** Longer than a run can wait and run: a run that finished after [Told.until] was made after this. */
    private const val LONGEST_S = 6 * 3600L

    /** The same rule the server mails by (`pings.py`), so the phone and the mail agree. */
    fun kind(r: Run, task: Task?): Kind? {
        if (r.trigger == "undo") return null
        if (r.asks) return Kind.Needs
        val failed = r.status in Run.FAILURES
        if (r.taskId == null) return when {
            failed -> Kind.Failed
            // A mail's answer goes back by mail.
            r.status == "done" && r.trigger != "mail" -> Kind.Finished
            else -> null
        }
        val rule = task?.notify ?: return null
        if (failed) {
            val fellBack = r.status == "limited" && r.agentId == null && task.fallbackAgent.isNotEmpty() && task.fallbackAgent != r.agent
            return if (rule == "never" || fellBack) null else Kind.Failed
        }
        return if (r.status == "done" && r.notify != "quiet" && (rule == "result" || rule == "changed" && r.notify == "notify")) Kind.Finished else null
    }

    /** The first look only takes note: what was there before signing in is on the screen already. */
    fun since(told: Told, copy: Copy, more: List<Run>): Pair<List<Item>, Told> {
        val finished = (copy.today.recent + more).distinctBy { it.id }
        val open = copy.today.needsYou.filterNot { Overlay.movedOn(it, copy.today.running + finished) }
        val fresh = finished.filter { !it.asks && (it.finishedAt ?: "") >= told.until && it.id !in told.runs }
        val items = if (told.until.isEmpty()) emptyList() else
            open.filter { it.id !in told.runs }.map { Item(Kind.Needs, it) } +
                fresh.mapNotNull { r -> kind(r, copy.task(r.taskId))?.takeIf { it != Kind.Needs }?.let { Item(it, r) } }
        // Open questions always stay on the list: however old, they never ring twice.
        val runs = open.map { it.id } + (fresh.map { it.id } + told.runs).distinct().take(KEEP)
        return items.sortedBy { it.run.finishedAt } to Told(copy.today.now.ifEmpty { told.until }, runs.distinct())
    }

    /** `/today` has the last 20 results. When all of them are news there may be more behind them. */
    fun needsMore(told: Told, copy: Copy): Boolean =
        told.until.isNotEmpty() && copy.today.recent.size >= 20 && copy.today.recent.all { (it.finishedAt ?: "") >= told.until }

    /** Runs are listed by when they were made, so older pages can still hold one that finished lately. */
    fun farEnough(told: Told, page: List<Run>): Boolean {
        val oldest = page.lastOrNull()?.createdAt?.let(Times::instant) ?: return true
        val since = Times.instant(told.until) ?: return true
        return oldest.isBefore(since.minusSeconds(LONGEST_S))
    }

    private const val KEEP = 300
}
