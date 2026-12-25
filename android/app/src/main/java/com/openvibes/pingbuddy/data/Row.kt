package com.openvibes.pingbuddy.data

import java.time.Duration
import java.time.Instant
import kotlinx.serialization.Serializable

/** What can be done without a connection. [starts]: it starts an agent, so it must not go out hours later by surprise. */
@Serializable
enum class What(val starts: Boolean = false) {
    Answer, FollowUp, Message, UndoChange, Stop, Pause, PauseAll,
    Run(true), Retry(true), Continue(true), Resume(true), ResumeAll(true),
}

/** One thing done on this phone, on its way to the server. [target] is the run, the task or the agent it is about. */
@Serializable
data class Row(
    val op: String, val what: What, val target: Int = 0, val text: String = "",
    /** What the person sees it by: the task's or the agent's name. */
    val title: String = "",
    /** When it was done here. */
    val at: String = "",
    /**
     * The server can't tell a second send from a second wish. So before the first send the newest run is written down
     * here, and a send whose answer got lost looks for its own run after it. See `Sync`.
     */
    val marker: Int? = null,
    /** The run that was still queued then, and its words: a message may be joined to it. */
    val queued: Int? = null, val was: String = "",
    /** It has gone out at least once, so it may have arrived. */
    val tried: Boolean = false,
    /** The server has it; kept only until a copy that knows about it is here. */
    val sent: Boolean = false,
) {
    /** Asked for too long ago to start by itself. A clock that was set back counts as too long. */
    fun isOld(now: Instant): Boolean = what.starts && runCatching { Duration.between(Instant.parse(at), now) }.getOrNull()?.let { it > FRESH || it.isNegative && it.abs() > FRESH } != false

    companion object { val FRESH: Duration = Duration.ofMinutes(10) }
}

/** A row the server said no to. The words and the reason stay until the owner has seen them. */
@Serializable data class Refused(val row: Row, val why: String)
