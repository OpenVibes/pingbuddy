package com.openvibes.pingbuddy.logic

import com.openvibes.pingbuddy.data.PbJson
import com.openvibes.pingbuddy.data.Schedule
import com.openvibes.pingbuddy.data.Task
import java.time.LocalDate
import java.time.LocalDateTime
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/** When a task runs, as it is typed. Every kind keeps its own values, so going back and forth loses nothing. */
@Serializable
data class Plan(
    val kind: String = "manual", val date: String = "", val time: String = "", val every: String = "30", val unit: String = "minutes", val between: Boolean = false,
    val from: String = "09:00", val to: String = "23:00", val times: List<String> = listOf("09:00"), val days: List<String> = WEEKDAYS, val day: String = "1", val cron: String = "0 9 * * 1-5",
) {
    fun schedule(): Schedule = when (kind) {
        "once" -> Schedule(kind, at = "$date $time")
        "every" -> Schedule(kind, minutes = (every.trim().toIntOrNull() ?: 0).coerceAtMost(100_000) * UNITS.getValue(unit), window = if (between) listOf(from, to) else null)
        "daily" -> Schedule(kind, times = times)
        "weekly" -> Schedule(kind, times = times, days = DAYS.keys.filter { it in days })
        "monthly" -> Schedule(kind, times = times, day = day.trim().toIntOrNull() ?: 0)
        "cron" -> Schedule(kind, cron = cron.trim())
        else -> Schedule("manual")
    }

    /** Fills in what [s] says and keeps the rest. */
    fun with(s: Schedule): Plan {
        val unit = s.minutes?.let { m -> if (m % 1440 == 0) "days" else if (m % 60 == 0) "hours" else "minutes" } ?: unit
        return copy(
            kind = s.kind, date = s.at?.substringBefore(' ') ?: date, time = s.at?.substringAfter(' ') ?: time,
            unit = unit, every = s.minutes?.let { "${it / UNITS.getValue(unit)}" } ?: every, between = if (s.kind == "every") s.window != null else between,
            from = s.window?.getOrNull(0) ?: from, to = s.window?.getOrNull(1) ?: to, times = s.times?.takeIf { it.isNotEmpty() } ?: times,
            days = s.days?.takeIf { it.isNotEmpty() } ?: days, day = s.day?.toString() ?: day, cron = s.cron ?: cron,
        )
    }

    companion object {
        val KINDS = listOf("manual" to "Manual", "once" to "Once", "every" to "Every", "daily" to "Daily", "weekly" to "Weekly", "monthly" to "Monthly", "cron" to "Cron")
        val DAYS = linkedMapOf("mon" to "Mon", "tue" to "Tue", "wed" to "Wed", "thu" to "Thu", "fri" to "Fri", "sat" to "Sat", "sun" to "Sun")
        val UNITS = linkedMapOf("minutes" to 1, "hours" to 60, "days" to 1440)
        private val WEEKDAYS = listOf("mon", "tue", "wed", "thu", "fri")

        /** "Once" starts at the next full hour but one. */
        fun fresh(now: LocalDateTime): Plan = now.plusHours(1).let { Plan(date = it.toLocalDate().toString(), time = "%02d:00".format(it.hour)) }
        fun date(p: Plan, today: LocalDate): LocalDate = runCatching { LocalDate.parse(p.date) }.getOrDefault(today)
    }
}

/** Everything a task has, as it is typed. [id] 0 is a new one. Numbers stay text until they are checked. */
@Serializable
data class Form(
    val id: Int = 0, val title: String = "", val prompt: String = "", val agentId: Int? = null, val agent: String = "claude", val model: String = "", val effort: String = "",
    val fallback: String = "", val mode: String = "fresh", val pingTarget: String = "", val folder: String = "", val runner: String = "any", val ownTools: Boolean = true, val tools: String = "",
    val enabled: Boolean = true, val timeLimit: String = "30", val perDay: String = "0", val overlap: String = "skip", val missed: String = "once", val retries: String = "0",
    val retryDelay: String = "10", val notify: String = "failure", val priority: String = "normal", val plan: Plan = Plan(),
    /** The newest task there was when "Save" was first pressed; set again only for a new form. See [savedAlready]. */
    val marker: Int? = null,
) {
    /** What stops it from being saved, in the web app's words. Null when nothing does. */
    fun problem(): String? {
        if (title.isBlank()) return "Give the task a title."
        if (prompt.isBlank()) return "Give the task a prompt."
        for ((words, name, range) in listOf(Triple(timeLimit, "Time limit", 1..240), Triple(perDay, "Runs per day", 0..1000), Triple(retries, "Retries", 0..3), Triple(retryDelay, "Retry after", 0..1440))) {
            val n = words.trim().toIntOrNull() ?: return "$name must be a whole number."
            if (n !in range) return "$name must be from ${range.first} to ${range.last}."
        }
        if (mode == "ping" && pingTarget.isBlank()) return "Pick the session to type into."
        if (plan.kind == "weekly" && plan.days.isEmpty()) return "Pick at least one day."
        return null
    }

    fun toolNames(): List<String> = tools.split(Regex("""[\s,]+""")).filter { it.isNotEmpty() }

    fun body(): JsonObject = buildJsonObject {
        put("title", title.trim()); put("prompt", prompt.trim())
        put("agent", agent); put("model", model.trim()); put("effort", effort.trim()); put("fallback_agent", fallback)
        put("folder", folder.trim()); put("runner", runner.trim().ifEmpty { "any" }); put("mode", mode); put("ping_target", pingTarget)
        put("schedule", PbJson.encodeToJsonElement(plan.schedule())); put("enabled", enabled)
        if (ownTools) put("tools", JsonNull) else putJsonArray("tools") { toolNames().forEach { add(it) } }
        put("time_limit_min", timeLimit.trim().toInt()); put("overlap", overlap); put("missed", missed); put("retries", retries.trim().toInt())
        put("retry_delay_min", retryDelay.trim().toInt()); put("max_runs_per_day", perDay.trim().toInt()); put("notify", notify); put("mail_priority", priority)
        put("agent_id", agentId?.let(::jsonOf) ?: JsonNull)
    }

    fun same(other: Form) = copy(marker = null) == other.copy(marker = null)

    companion object {
        private fun jsonOf(n: Int) = kotlinx.serialization.json.JsonPrimitive(n)

        fun of(t: Task, now: LocalDateTime) = Form(
            t.id, t.title, t.prompt, t.agentId, t.agent, t.model, t.effort, t.fallbackAgent, t.mode, t.pingTarget, t.folder, t.runner, t.tools == null, t.tools.orEmpty().joinToString(", "),
            t.enabled, "${t.timeLimitMin}", "${t.maxRunsPerDay}", t.overlap, t.missed, "${t.retries}", "${t.retryDelayMin}", t.notify, t.mailPriority, Plan.fresh(now).with(t.schedule),
        )

        /** After a lost answer: the task this form already made, so that a second "Save" makes no second task. */
        fun savedAlready(f: Form, tasks: List<Task>): Task? = f.marker?.let { m -> tasks.firstOrNull { it.id > m && it.title == f.title.trim().replace(Regex("""\s+"""), " ") && it.prompt == f.prompt.trim() } }

        val OVERLAP = listOf("skip" to "Skip the new run", "queue" to "Queue it (one waits)", "stop" to "Stop the old run, then start")
        val MISSED = listOf("once" to "Run once when back", "skip" to "Skip it")
        val NOTIFY = listOf("failure" to "Only when it fails", "changed" to "When there's something new", "result" to "Every result", "never" to "Never")
        val PRIORITY = listOf("low" to "Low", "normal" to "Normal", "high" to "High")
        val MODES = listOf(
            Triple("fresh", "Fresh", "A new headless session each run."),
            Triple("visible", "Visible", "The CLI opens in a tmux session on the runner, so you can watch and steer it."),
            Triple("ping", "Ping", "The prompt is typed into an agent session you keep open in tmux."),
        )
    }
}

/** Common tasks to begin with. Picking one only fills the form. */
data class Starter(val title: String, val about: String, val prompt: String, val schedule: Schedule, val notify: String) {
    fun fill(f: Form) = f.copy(title = title, prompt = prompt, notify = notify, plan = f.plan.with(schedule))

    companion object {
        private val weekdays = listOf("mon", "tue", "wed", "thu", "fri")
        val all = listOf(
            Starter("Morning brief", "Daily at 08:30", "Look at what got done yesterday, which of my web apps are down and what is unread in my mail. Write one short brief: what changed, what is due today, and one thing I should not forget.", Schedule("daily", times = listOf("08:30")), "result"),
            Starter("Paper watch", "Weekdays at 09:00", "Find new arXiv papers on my topics since the last run. Add each new one to my reading list with one line on why it matters. Skip what is already listed.", Schedule("weekly", times = listOf("09:00"), days = weekdays), "changed"),
            Starter("Post ideas", "Daily at 21:00", "Look at what got done today and suggest three short posts about real progress. Drafts only: never post anything.", Schedule("daily", times = listOf("21:00")), "changed"),
            Starter("Server health", "Every hour, quiet unless something is wrong", "Check disk space, containers and failed services. Report only what is broken or got worse since the last run. When all is well, end quietly.", Schedule("every", minutes = 60), "changed"),
            Starter("Deadline nudge", "Daily at 10:00", "Look through my documents for deadlines in the next 7 days. Tell me which are close and what is still missing. Say nothing when there are none.", Schedule("daily", times = listOf("10:00")), "changed"),
            Starter("Weekly cleanup", "Sundays at 11:00", "Find old Docker images, logs and trash folders that can go. Report what could be removed and how much space it frees. Delete nothing.", Schedule("weekly", times = listOf("11:00"), days = listOf("sun")), "result"),
        )
    }
}
