package com.openvibes.pingbuddy.data

import com.openvibes.pingbuddy.logic.Overlay
import com.openvibes.pingbuddy.logic.Told
import java.io.File
import java.io.IOException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable

/**
 * What the phone keeps for one account on one server: the last copy, what waits to be sent, what its owner was told, and the
 * runs that were opened. Each file is replaced in one step, so a crash or an empty battery leaves the old one whole.
 */
class Book(val dir: File) {
    @Serializable
    private data class Outbox(
        val rows: List<Row> = emptyList(),
        /** Asked for more than ten minutes ago and never sent: only the owner can say whether they still should start. */
        val old: List<Row> = emptyList(),
        val refused: List<Refused> = emptyList(),
    )

    private var base = Copy()
    private var loaded = false
    private var outbox = read("outbox.json", Outbox.serializer()) ?: Outbox()

    private val shown = MutableStateFlow(base)
    private val waits = MutableStateFlow<List<Row>>(emptyList())
    private val asks = MutableStateFlow<List<Row>>(emptyList())
    private val problems = MutableStateFlow<List<Refused>>(emptyList())
    private val ready = MutableStateFlow(false)

    init {
        dir.mkdirs()
        publish()
    }

    /** The copy with this phone's own changes on it: what every screen, the widget and the tile read. */
    val view: StateFlow<Copy> = shown
    /** Not on the server yet, in the order they were made. */
    val waiting: StateFlow<List<Row>> = waits
    val old: StateFlow<List<Row>> = asks
    val refused: StateFlow<List<Refused>> = problems
    val isLoaded: StateFlow<Boolean> = ready
    val owner: String get() = dir.name

    @Synchronized
    fun load(): Copy {
        if (!loaded) {
            base = read("copy.json", Copy.serializer()) ?: Copy()
            loaded = true
            publish()
        }
        return shown.value
    }

    // ---- the outbox

    /** On the disk when this returns. If the disk is full it throws, and nothing has changed. */
    @Synchronized
    fun add(row: Row) = save(outbox.copy(rows = outbox.rows.filterNot { !it.tried && takesPlaceOf(row, it) } + row))

    /** Pause and Resume tapped in turn while offline: only the last one counts. */
    private fun takesPlaceOf(new: Row, old: Row): Boolean {
        val all = setOf(What.PauseAll, What.ResumeAll)
        val one = setOf(What.Pause, What.Resume)
        return new.target == old.target && (new.what in all && old.what in all || new.what in one && old.what in one)
    }

    @Synchronized
    fun next(): Row? = outbox.rows.firstOrNull { !it.sent }

    /** Rows the server already has: the next copy that is asked for knows about them. */
    @Synchronized
    fun sentNow(): Set<String> = outbox.rows.filter { it.sent }.map { it.op }.toSet()

    @Synchronized
    fun update(row: Row) = save(outbox.copy(rows = outbox.rows.map { if (it.op == row.op) row else it }))

    /** Gone from the outbox: done long ago, or with a reason, refused. */
    @Synchronized
    fun drop(op: String, why: String? = null) {
        val row = outbox.rows.firstOrNull { it.op == op } ?: return
        save(outbox.copy(rows = outbox.rows - row, refused = outbox.refused + listOfNotNull(why?.let { Refused(row, it) })))
    }

    /** Too old to start by itself. Null when it isn't there any more. */
    @Synchronized
    fun ask(op: String): Row? {
        val row = outbox.rows.firstOrNull { it.op == op } ?: return null
        save(outbox.copy(rows = outbox.rows - row, old = outbox.old.filterNot { it.what == row.what && it.target == row.target } + row))
        return row
    }

    /** The owner has decided, or has read why something was refused. */
    @Synchronized
    fun settle(op: String): Row? {
        val row = outbox.old.firstOrNull { it.op == op } ?: outbox.refused.firstOrNull { it.row.op == op }?.row ?: return null
        save(outbox.copy(old = outbox.old.filterNot { it.op == op }, refused = outbox.refused.filterNot { it.row.op == op }))
        return row
    }

    /** Taken back before it ever went out. False when it is too late for that. */
    @Synchronized
    fun takeBack(op: String): Boolean {
        val row = outbox.rows.firstOrNull { it.op == op && !it.tried && !it.sent } ?: return false
        save(outbox.copy(rows = outbox.rows - row))
        return true
    }

    // ---- the copy

    /** A new copy from the server, which knows about everything in [included]. */
    @Synchronized
    fun replace(copy: Copy, included: Set<String>) {
        loaded = true
        base = copy
        write("copy.json", Copy.serializer(), base)
        save(outbox.copy(rows = outbox.rows.filterNot { it.op in included }))
    }

    var told: Told
        @Synchronized get() = read("told.json", Told.serializer()) ?: Told()
        @Synchronized set(value) = write("told.json", Told.serializer(), value)

    // ---- runs that were opened, and lists that were looked at

    @Synchronized
    fun list(name: String): Runs? = read("lists/$name.json", Runs.serializer())

    @Synchronized
    fun keepList(name: String, runs: Runs) = write("lists/$name.json", Runs.serializer(), runs)

    @Synchronized
    fun transcript(run: Int): Transcript? = read("runs/$run.json", Transcript.serializer())

    @Synchronized
    fun keep(t: Transcript) {
        write("runs/${t.run.id}.json", Transcript.serializer(), t)
        val all = File(dir, "runs").listFiles().orEmpty().sortedByDescending { it.lastModified() }
        all.drop(RUNS).forEach { it.delete() }
    }

    /** Signed out: the copy goes. What waits stays for the next time this account signs in here. */
    @Synchronized
    fun forgetCopy() {
        base = Copy(); loaded = true
        listOf("copy.json", "told.json").forEach { File(dir, it).delete() }
        listOf("runs", "lists").forEach { File(dir, it).deleteRecursively() }
        save(outbox.copy(rows = outbox.rows.filterNot { it.sent }))
        if (outbox == Outbox()) dir.deleteRecursively()
    }

    private fun save(new: Outbox) {
        if (new == outbox) return publish()
        write("outbox.json", Outbox.serializer(), new)
        outbox = new
        publish()
    }

    private fun publish() {
        shown.value = Overlay.apply(base, outbox.rows)
        waits.value = outbox.rows.filterNot { it.sent }
        asks.value = outbox.old
        problems.value = outbox.refused
        ready.value = loaded
    }

    private fun <T> read(name: String, s: KSerializer<T>): T? = runCatching { PbJson.decodeFromString(s, File(dir, name).readText()) }.getOrNull()

    private fun <T> write(name: String, s: KSerializer<T>, value: T) {
        val file = File(dir, name)
        file.parentFile?.mkdirs()
        val new = File(dir, "$name.new")
        new.outputStream().use { out ->
            out.write(PbJson.encodeToString(s, value).toByteArray())
            out.fd.sync()
        }
        if (!new.renameTo(file)) throw IOException("Couldn't save $name")
    }

    companion object {
        private const val RUNS = 60

        /** How many rows wait in another account's folder. */
        fun waitingIn(dir: File): Int = runCatching { PbJson.decodeFromString(Outbox.serializer(), File(dir, "outbox.json").readText()).rows.count { !it.sent } }.getOrDefault(0)
    }
}
