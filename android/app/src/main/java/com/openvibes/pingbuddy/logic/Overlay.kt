package com.openvibes.pingbuddy.logic

import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.NextUp
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.What

/** The server's copy with what this phone did on top, so a tap shows at once, also without a connection. */
object Overlay {
    fun apply(copy: Copy, rows: List<Row>): Copy {
        val paused = mutableMapOf<Int, Boolean>()
        var all = copy.today.paused
        val answered = mutableSetOf<Int>()
        for (r in rows) when (r.what) {
            What.Pause -> paused[r.target] = true
            What.Resume -> paused[r.target] = false
            What.PauseAll -> all = true
            What.ResumeAll -> all = false
            What.Answer -> answered += r.target
            else -> Unit
        }
        val tasks = copy.tasks.map { t -> paused[t.id]?.takeIf { it != t.paused }?.let { t.copy(paused = it, nextRunAt = if (it) null else t.nextRunAt) } ?: t }
        val seen = copy.today.running + copy.today.recent
        return copy.copy(
            tasks = tasks,
            today = copy.today.copy(
                paused = all,
                needsYou = copy.today.needsYou.filter { it.id !in answered && !movedOn(it, seen) },
                next = copy.today.next.filter { paused[it.task.id] != true }.map { n -> NextUp(tasks.firstOrNull { it.id == n.task.id } ?: n.task, n.at) },
            ),
        )
    }

    /**
     * The server keeps an agent's question open when it was answered by a plain message (as the web app's chat does).
     * A later turn that a person started means the conversation went on, so the question isn't asked any more.
     */
    fun movedOn(question: Run, seen: List<Run>): Boolean =
        question.taskId == null && question.agentId != null && seen.any { it.agentId == question.agentId && it.taskId == null && it.id > question.id && it.trigger in SPOKEN }

    private val SPOKEN = setOf("message", "press", "mail", "reply", "continue")
}
