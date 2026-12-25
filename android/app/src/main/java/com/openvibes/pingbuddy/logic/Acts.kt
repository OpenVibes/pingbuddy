package com.openvibes.pingbuddy.logic

import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import java.time.Instant
import java.util.UUID
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** What a tap means, as a row for the outbox, and what a row says to the server. */
class Acts(private val now: Instant) {
    private fun row(what: What, target: Int, title: String, text: String = "") = Row(UUID.randomUUID().toString(), what, target, text.trim(), title, now.toString())

    fun answer(run: Int, title: String, text: String) = row(What.Answer, run, title, text)
    fun followUp(run: Run, title: String, text: String) = row(What.FollowUp, run.id, title, text)
    fun proceed(run: Run, title: String, text: String) = row(What.Continue, run.id, title, text)
    fun retry(run: Run, title: String) = row(What.Retry, run.id, title)
    fun stop(run: Int, title: String) = row(What.Stop, run, title)
    fun runNow(task: Task) = row(What.Run, task.id, task.title)
    fun pause(task: Task, on: Boolean) = row(if (on) What.Pause else What.Resume, task.id, task.title)
    fun pauseAll(on: Boolean) = row(if (on) What.PauseAll else What.ResumeAll, 0, "All runs")
    fun message(agent: Agent, text: String) = row(What.Message, agent.id, agent.name, text)
    fun undoChange(agent: Agent, commit: String) = row(What.UndoChange, agent.id, agent.name, commit)

    /** The same wish again, from now on: after "Run it now?" or "Try again". */
    fun again(row: Row) = Row(UUID.randomUUID().toString(), row.what, row.target, row.text, row.title, now.toString())

    data class Request(val method: String, val path: String, val body: JsonObject)

    companion object {
        fun request(r: Row): Request {
            val text = buildJsonObject { put("text", r.text) }
            val none = JsonObject(emptyMap())
            return when (r.what) {
                What.Answer, What.FollowUp -> Request("POST", "/runs/${r.target}/reply", text)
                What.Continue -> Request("POST", "/runs/${r.target}/continue", text)
                What.Retry -> Request("POST", "/runs/${r.target}/retry", none)
                What.Stop -> Request("POST", "/runs/${r.target}/stop", none)
                What.Run -> Request("POST", "/tasks/${r.target}/run", buildJsonObject { put("prompt_extra", "") })
                What.Pause -> Request("POST", "/tasks/${r.target}/pause", none)
                What.Resume -> Request("POST", "/tasks/${r.target}/resume", none)
                What.PauseAll, What.ResumeAll -> Request("PATCH", "/settings", buildJsonObject { put("paused", r.what == What.PauseAll) })
                What.Message -> Request("POST", "/agents/${r.target}/message", text)
                What.UndoChange -> Request("POST", "/agents/${r.target}/undo", buildJsonObject { put("commit", r.text) })
            }
        }

        /** Sending these a second time would do it twice, so a lost answer has to be looked up first. */
        fun makesRun(what: What) = what in setOf(What.FollowUp, What.Continue, What.Retry, What.Run, What.Message, What.UndoChange)

        /** Which runs to look through for the one this row made. */
        fun lookAt(r: Row, taskOf: Int?, agentOf: Int?): Map<String, Any?> = when (r.what) {
            What.Run -> mapOf("task_id" to r.target, "limit" to 50)
            What.Message, What.UndoChange -> mapOf("agent" to r.target, "limit" to 50)
            else -> if (taskOf != null) mapOf("task_id" to taskOf, "limit" to 50) else mapOf("agent" to agentOf, "limit" to 50)
        }

        /** Before the first send: the newest run there is, and the queued one a message would be joined to. */
        fun mark(r: Row, runs: List<Run>): Row {
            val waiting = runs.firstOrNull { it.status == "queued" && it.taskId == null }.takeIf { r.what == What.Message }
            return r.copy(marker = runs.maxOfOrNull { it.id } ?: 0, queued = waiting?.id, was = waiting?.input.orEmpty())
        }

        /** After a lost answer: the run this row made, or null when it never arrived. */
        fun arrived(r: Row, runs: List<Run>): Run? {
            val marker = r.marker ?: return null
            return runs.filter { it.id > marker }.lastOrNull {
                when (r.what) {
                    What.Run -> it.trigger == "manual"
                    What.Retry -> it.trigger == "manual" || it.taskId == null
                    What.Continue -> it.trigger == "continue" && it.parentRunId == r.target
                    What.FollowUp -> it.parentRunId == r.target && it.trigger == "reply"
                    What.Message -> it.trigger == "message" && r.text in it.input
                    What.UndoChange -> it.trigger == "undo" && it.input == r.text
                    else -> false
                }
            } ?: runs.firstOrNull { r.what == What.Message && it.id == r.queued && it.input != r.was && r.text in it.input }
        }

        /** The pause before the next try: 5 s, doubling, 15 minutes at most. */
        fun pause(tries: Int): Long = (5_000L shl tries.coerceAtMost(8)).coerceAtMost(900_000L)
    }
}
