package com.openvibes.pingbuddy.logic

import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Event
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What

enum class Tone { Plain, Live, Ok, Bad, Warn }

/** The web app's words, so both say the same. */
object Say {
    const val MIN_PASSWORD = 10
    val clis = listOf("claude", "codex", "agy", "opencode", "gemini")

    val status = mapOf(
        "queued" to ("Queued" to Tone.Plain), "taken" to ("Starting" to Tone.Live), "running" to ("Running" to Tone.Live), "done" to ("Done" to Tone.Ok),
        "failed" to ("Failed" to Tone.Bad), "stopped" to ("Stopped" to Tone.Plain), "timeout" to ("Timed out" to Tone.Bad), "limited" to ("Usage limit" to Tone.Warn),
        "needs_you" to ("Needs you" to Tone.Warn), "cancelled" to ("Cancelled" to Tone.Plain), "skipped" to ("Skipped" to Tone.Plain),
    )
    val trigger = mapOf(
        "schedule" to "on schedule", "manual" to "run by hand", "retry" to "retry", "reply" to "reply", "undo" to "undo", "catchup" to "catch-up", "event" to "event",
        "fallback" to "fallback agent", "message" to "message", "press" to "button press", "setup" to "setup", "mail" to "mail", "continue" to "continued",
    )
    val agentStatus = mapOf("idle" to "Idle", "working" to "Working", "needs_you" to "Needs you", "off" to "Off")
    private val spoken = setOf("message", "press", "setup", "mail", "continue")

    fun chip(r: Run): Pair<String, Tone> = when {
        r.status == "needs_you" && r.reply.isNotEmpty() -> "Answered" to Tone.Plain
        r.status == "done" && r.notify == "quiet" -> "Done · quiet" to Tone.Ok
        else -> chip(r.status)
    }
    fun chip(s: String): Pair<String, Tone> = status[s] ?: (s to Tone.Plain)

    fun cli(agent: String, model: String) = agent + if (model.isEmpty()) "" else " · $model"
    fun trigger(r: Run) = trigger[r.trigger] ?: r.trigger

    /** An agent's own turns stand under its name; a task's runs under the task's. */
    fun title(r: Run, agent: Agent?): String =
        if ((r.taskTitle.isEmpty() || r.trigger in spoken) && agent != null) agent.name else r.taskTitle.ifEmpty { agent?.name ?: "Run" }
    fun title(r: Run, c: Copy) = title(r, c.agent(r.agentId))

    /** One line on what came out. */
    fun outcome(r: Run): String = plain(r.summary).ifEmpty { firstLine(r.error).ifEmpty { firstLine(r.question).ifEmpty { if (r.going) "Going…" else "No result" } } }

    fun meta(r: Run, t: Times, number: Boolean = false): String = listOfNotNull(
        "#${r.number}".takeIf { number }, trigger(r),
        r.finishedAt?.let(t::at) ?: r.startedAt?.let { "started " + t.at(it) } ?: t.at(r.createdAt),
        r.durationS?.let(Times::duration),
    ).joinToString(" · ")

    fun next(task: Task, t: Times) = if (task.nextRunAt != null) "Next ${t.next(task.nextRunAt)}" else if (task.paused) "Schedule paused" else "No next run"

    /** A line of Markdown without its signs. */
    fun plain(line: String) = line.replace(Regex("""\*\*|`|^#+\s+"""), "")

    fun firstLine(s: String) = s.lineSequence().firstOrNull { it.isNotBlank() }?.trim().orEmpty()

    /** "Bash: ls -la" is a tool and what it got. */
    fun tool(text: String): Pair<String, String> {
        val cut = text.indexOf(": ")
        return if (cut in 1..39) text.take(cut) to text.substring(cut + 2) else text to ""
    }

    /** The last thing a running agent did, in one line. */
    fun lastLine(events: List<Event>): String {
        val e = events.lastOrNull { it.kind != "tool_result" && it.text.isNotBlank() } ?: return ""
        val line = firstLine(e.text)
        return if (e.kind == "tool") line else plain(line)
    }

    /** MEMORY.md as a list: one item per bullet or plain line, headings left out. */
    fun memory(text: String): List<String> = text.lines().map { it.trim() }.filter { it.isNotEmpty() && !it.startsWith("#") }.map { it.replace(Regex("""^([-*+]|\d+[.)])\s+"""), "") }

    fun runners(c: Copy): Int = c.today.runners.count { it.online }

    // ---- what was done here

    private fun name(r: Row) = "“${r.title}”"

    /** Right after a tap, before the server has answered. */
    fun doing(r: Row): String = when (r.what) {
        What.Answer -> "Sending your answer…"
        What.FollowUp, What.Message -> "Sending…"
        What.Run, What.Retry -> "Asking for a run of ${name(r)}…"
        What.Continue -> "Opening the conversation…"
        What.Stop -> "Stopping ${name(r)}…"
        What.Pause -> "${name(r)} is paused."
        What.Resume -> "${name(r)} runs on schedule again."
        What.PauseAll -> "All runs are paused. Running ones go on."
        What.ResumeAll -> "Runs resumed."
        What.UndoChange -> "Undoing it: the undo runs next in the queue."
    }

    /** While it waits for a connection. */
    fun waits(r: Row): String = when (r.what) {
        What.Answer -> "Your answer to ${name(r)}"
        What.FollowUp -> "Your reply to ${name(r)}"
        What.Message -> "Your message to ${r.title}"
        What.Run, What.Retry -> "Run ${name(r)}"
        What.Continue -> "Continue ${name(r)}"
        What.Stop -> "Stop ${name(r)}"
        What.Pause -> "Pause ${name(r)}"
        What.Resume -> "Resume ${name(r)}"
        What.PauseAll -> "Pause all runs"
        What.ResumeAll -> "Resume all runs"
        What.UndoChange -> "Undo a change of ${r.title}"
    }

    /** Asked for more than ten minutes ago and never sent. */
    fun stillWanted(r: Row): String = when (r.what) {
        What.Resume -> "Resume ${name(r)} now?"
        What.ResumeAll -> "Resume all runs now?"
        What.Continue -> "Continue ${name(r)} now?"
        else -> "Run ${name(r)} now?"
    }
    fun go(r: Row): String = when (r.what) { What.Resume, What.ResumeAll -> "Resume"; What.Continue -> "Continue"; else -> "Run now" }

    /** When the server has made the run. */
    fun made(run: Run): String = when {
        run.status == "skipped" -> "Skipped: ${run.error.ifEmpty { "a run of this task is still going" }.trimEnd('.')}."
        run.taskId == null -> "Turn #${run.number} is queued."
        else -> "Run #${run.number} is queued."
    }
}
