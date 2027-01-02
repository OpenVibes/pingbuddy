@file:OptIn(ExperimentalSerializationApi::class)

package com.openvibes.pingbuddy.data

import kotlinx.serialization.EncodeDefault
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNamingStrategy
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** The server's shapes (CONTRACT.md). Unknown fields are fine: the server may be newer than the app. */
val PbJson = Json {
    ignoreUnknownKeys = true
    coerceInputValues = true
    explicitNulls = false
    namingStrategy = JsonNamingStrategy.SnakeCase
}

fun JsonElement?.string(): String? = (this as? JsonPrimitive)?.contentOrNull

/** What a signed-in person is allowed to do. Older servers send no [features]; there nothing is hidden. */
data class Rights(
    val admin: Boolean = false,
    val features: Set<String>? = null,
    val status: String = "active",
) {
    val waiting get() = status == "waiting"
    val blocked get() = status == "blocked"
    fun may(feature: String) = admin || features == null || feature in features
    val canSee get() = !waiting && !blocked && may("see")
    val canRun get() = canSee && may("run")
    val canAgents get() = canSee && may("agents")
}

@Serializable
data class User(
    val id: Int = 0,
    val email: String = "",
    val name: String = "",
    val role: String = "member",
    val createdAt: String = "",
    val admin: Boolean? = null,
    val features: List<String>? = null,
    val status: String = "active",
) {
    /** Older servers send neither `admin` nor `features`; there the old `role == "owner"` decides. */
    val isAdmin get() = admin ?: (role == "owner")
    val isOwner get() = isAdmin
    /** An admin decides on the server. Servers from before that don't say, and refuse nothing. */
    fun may(feature: String) = isAdmin || features == null || feature in features
    fun rights() = Rights(isAdmin, features?.toSet(), status)
}

@Serializable data class RunBrief(val id: Int, val number: Int = 0, val status: String = "", val finishedAt: String? = null, val summary: String = "")

@Serializable
data class Run(
    val id: Int, val taskId: Int? = null, val taskTitle: String = "", val number: Int = 0, val trigger: String = "", val status: String = "",
    val scheduledFor: String = "", val createdAt: String = "", val startedAt: String? = null, val finishedAt: String? = null, val runner: String = "",
    val agent: String = "", val model: String = "", val mode: String = "fresh", val sessionId: String = "", val parentRunId: Int? = null, val attempt: Int = 1,
    val exitCode: Int? = null, val durationS: Double? = null, val tokensIn: Int? = null, val tokensOut: Int? = null, val costUsd: Double? = null,
    val result: String = "", val summary: String = "", val notify: String? = null, val question: String = "", val reply: String = "", val error: String = "",
    val diffstat: String = "", val payload: JsonObject? = null, val agentId: Int? = null, val input: String = "", val commit: String = "", val changed: List<String> = emptyList(),
) {
    /** Queued, starting or running. */
    val going get() = status in GOING
    val asks get() = status == "needs_you" && reply.isEmpty()
    val canContinue get() = !going && sessionId.isNotEmpty() && agent in RESUMABLE

    companion object {
        val GOING = setOf("queued", "taken", "running")
        val FAILURES = setOf("failed", "timeout", "limited")
        private val RESUMABLE = setOf("claude", "codex", "opencode")
    }
}

@Serializable data class Event(val seq: Int, val at: String = "", val kind: String = "", val text: String = "")

@Serializable
data class Schedule(
    /** Always written: a default value would be left out, and the server needs it. */
    @EncodeDefault val kind: String = "manual", val at: String? = null, val minutes: Int? = null, val times: List<String>? = null, val days: List<String>? = null,
    val day: Int? = null, val cron: String? = null, val window: List<String>? = null,
)

@Serializable
data class Task(
    val id: Int, val title: String = "", val prompt: String = "", val agent: String = "claude", val model: String = "", val effort: String = "", val fallbackAgent: String = "",
    val folder: String = "", val runner: String = "any", val mode: String = "fresh", val pingTarget: String = "", val schedule: Schedule = Schedule(), val scheduleText: String = "",
    val enabled: Boolean = true, val paused: Boolean = false, val tools: List<String>? = null, val timeLimitMin: Int = 30, val overlap: String = "skip", val missed: String = "once",
    val retries: Int = 0, val retryDelayMin: Int = 10, val maxRunsPerDay: Int = 0, val notify: String = "failure", val mailPriority: String = "normal",
    val eventUrl: String? = null, val nextRunAt: String? = null, val lastRun: RunBrief? = null, val runCount: Int = 0, val agentId: Int? = null, val deletedAt: String? = null,
)

/** An agent CLI that is open in tmux on a runner: what "Ping" can type into. */
@Serializable data class Pane(val target: String, val agent: String = "", val cwd: String = "", val sandboxed: Boolean = false)

@Serializable
data class Runner(
    val name: String, val agents: List<String> = emptyList(), val slots: Int = 0, val busy: Int = 0, val lastSeen: String = "", val online: Boolean = false, val sessions: List<Pane> = emptyList(),
)

@Serializable data class NextUp(val task: Task, val at: String = "")

@Serializable
data class Today(
    val now: String = "", val tz: String = "UTC", val paused: Boolean = false, val running: List<Run> = emptyList(), val next: List<NextUp> = emptyList(),
    val needsYou: List<Run> = emptyList(), val recent: List<Run> = emptyList(), val runners: List<Runner> = emptyList(),
) {
    /** How many really run; [running] also has those that wait for a runner. */
    val active get() = running.count { it.status != "queued" }
}

@Serializable data class Commit(val commit: String, val subject: String = "", val at: String? = null, val files: List<String> = emptyList())
@Serializable
data class Profile(val instructions: String = "", val memory: String = "", val skills: List<String> = emptyList(), val commit: String = "", val updatedAt: String? = null, val history: List<Commit> = emptyList())
@Serializable data class Mailbox(val address: String = "", val ok: Boolean? = null, val error: String = "")
@Serializable data class ChatLink(val linked: Boolean = false, val error: String = "")

@Serializable
data class Agent(
    val id: Int, val slug: String = "", val name: String = "", val role: String = "", val agent: String = "", val model: String = "", val effort: String = "", val folder: String = "",
    val runner: String = "any", val skills: List<String> = emptyList(), val timeLimitMin: Int = 20, val maxTurnsPerDay: Int = 0, val enabled: Boolean = true, val sessionId: String = "",
    val status: String = "", val statusLine: String = "", val pingset: ChatLink = ChatLink(), val mailbox: Mailbox = Mailbox(), val profile: Profile = Profile(),
    val lastTurn: RunBrief? = null, val turnCount: Int = 0,
)

/** What the phone keeps to show without a connection. [here] is this phone's clock when it was fetched. */
@Serializable
data class Copy(
    val here: Long = 0, val today: Today = Today(), val tasks: List<Task> = emptyList(), val agents: List<Agent> = emptyList(),
) {
    val isEmpty get() = here == 0L
    fun task(id: Int?) = tasks.firstOrNull { it.id == id }
    fun agent(id: Int?) = agents.firstOrNull { it.id == id }
    fun run(id: Int) = (today.needsYou + today.running + today.recent).firstOrNull { it.id == id }
}

/** One run as it was last read, with what the agent said. [left] counts lines at the start that were too many to keep. */
@Serializable data class Transcript(val run: Run, val prompt: String = "", val events: List<Event> = emptyList(), val left: Int = 0, val here: Long = 0)

// ---- answers with one field
@Serializable data class Tasks(val tasks: List<Task> = emptyList())
@Serializable data class Agents(val agents: List<Agent> = emptyList())
@Serializable data class Runs(val runs: List<Run> = emptyList(), val hasMore: Boolean = false)
@Serializable data class OneRun(val run: Run, val prompt: String = "")
@Serializable data class Events(val events: List<Event> = emptyList(), val done: Boolean = false)
@Serializable data class Preview(val next: List<String> = emptyList(), val text: String = "")
@Serializable data class Parsed(val schedule: Schedule? = null, val text: String = "")
@Serializable data class Me(val user: User? = null)
@Serializable data class Session(val token: String, val user: User = User())
@Serializable data class SsoState(val name: String = "", val start: String = "")
@Serializable data class AuthState(val needsOwner: Boolean = false, val registrationOpen: Boolean = false, val sso: SsoState? = null)
@Serializable data class Health(val app: String = "", val version: String = "", val ok: Boolean = false)
@Serializable data class Key(val id: Int, val name: String = "", val scope: String = "", val lastUsedAt: String? = null)
@Serializable data class Keys(val keys: List<Key> = emptyList())
@Serializable data class NewKey(val key: Key, val token: String = "")
@Serializable data class Problem(val detail: JsonElement? = null)
