package com.openvibes.pingbuddy

import android.app.Application
import androidx.glance.appwidget.updateAll
import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Book
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.KeystoreLock
import com.openvibes.pingbuddy.data.Live
import com.openvibes.pingbuddy.data.Lock
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Session
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.data.Sync
import com.openvibes.pingbuddy.data.User
import com.openvibes.pingbuddy.data.string
import com.openvibes.pingbuddy.logic.Acts
import com.openvibes.pingbuddy.logic.Item
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.service.LiveService
import com.openvibes.pingbuddy.service.Notifier
import com.openvibes.pingbuddy.service.PauseTile
import com.openvibes.pingbuddy.service.SyncWorker
import com.openvibes.pingbuddy.widget.NowWidget
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.time.Instant
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull

open class PingBuddyApp : Application() {
    /** Work that must finish even when the screen that asked for it is gone. */
    val appScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lateinit var store: Store
        private set
    lateinit var notifier: Notifier
        private set
    lateinit var live: Live
        private set
    private lateinit var sync: Sync
    private val current = MutableStateFlow<Book?>(null)

    /** This account's copy and outbox. Null when nobody is signed in. */
    val book: StateFlow<Book?> = current

    /** Whether the last try reached the server. */
    val reachable = MutableStateFlow(true)

    /** The server's own sentence when a request was refused with 403; empty otherwise. */
    val refusedBy = MutableStateFlow("")

    private val rightsNow = MutableStateFlow(Rights())
    /** What the signed-in person may do; updated from session and `/auth/me`. */
    val rights: StateFlow<Rights> = rightsNow

    fun canUse(): Boolean = rightsNow.value.canSee

    /** The app is on the screen: notifications still come, without a sound. */
    var inFront = false

    /** What happened to a row, for the line at the bottom of the screen. */
    sealed interface Outcome {
        val row: Row
        data class Sent(override val row: Row, val run: Run?) : Outcome
        data class No(override val row: Row, val why: String) : Outcome
    }
    private val told = MutableSharedFlow<Outcome>(extraBufferCapacity = 20)
    val outcomes: SharedFlow<Outcome> = told

    private var tries = 0
    private var again: Job? = null
    private val listening = Mutex()

    protected open fun lock(): Lock = KeystoreLock
    open fun now(): Instant = Instant.now()
    fun view(): Copy = current.value?.view?.value ?: Copy()
    fun times() = Times(now(), Times.zone(view().today.tz))
    fun acts() = Acts(now())

    override fun onCreate() {
        super.onCreate()
        store = Store(this, lock())
        rightsNow.value = store.rights()
        notifier = Notifier(this).apply { createChannels() }
        live = Live({ current.value }, { store.api() }) { now().toEpochMilli() }
        sync = Sync({ current.value }, { store.api() }, ::now, Told())
        if (store.owner.isNotEmpty()) {
            val b = Book(File(books, store.owner))
            current.value = b
            // The copy may take a moment to read; the outbox doesn't wait for it.
            appScope.launch {
                withContext(Dispatchers.IO) { b.load() }
                startWatching()
            }
        }
    }

    private inner class Told : Sync.Teller {
        override fun sent(row: Row, run: Run?) {
            told.tryEmit(Outcome.Sent(row, run))
            notifier.sent(row)
        }
        override fun refused(row: Row, why: String) {
            told.tryEmit(Outcome.No(row, why))
            if (!inFront) notifier.refused(row, why)
        }
        override fun old(row: Row) { if (!inFront) notifier.stillWanted(row) }
        override suspend fun news(items: List<Item>, copy: Copy) = withContext(Dispatchers.Main) {
            notifier.show(items.filterNot { live.reading(it.run.id) && inFront }, copy)
            // Answered on the web, by mail or in the chat: it needs nobody any more.
            notifier.keepOnly(copy.today.needsYou.map { it.id }.toSet())
        }
    }

    private val books get() = File(filesDir, "books")

    fun api(): Api? = store.api()

    fun startWatching() {
        if (!canUse()) {
            LiveService.sync(this, false)
            return
        }
        SyncWorker.schedule(this)
        LiveService.sync(this, store.stayConnected)
    }

    // ---- what the person does

    /** On the disk, on the screen and in the widget at once; on the server when it can be reached. The reason, if it couldn't be kept. Without [send] the caller does that. */
    fun change(row: Row, send: Boolean = true): String? {
        val b = current.value ?: return "Sign in to PingBuddy first."
        try {
            b.add(row)
        } catch (_: IOException) {
            return "Not sent: this phone's storage is full."
        }
        appScope.launch {
            surfaces()
            if (send) trySync()
        }
        return null
    }

    /** "Run now", "No" and "Try again" on something that didn't go out by itself. The caller sends. */
    fun settle(op: String, yes: Boolean): Row? {
        val row = current.value?.settle(op) ?: return null
        notifier.cancelOp(op)
        return if (yes) acts().again(row).also { change(it, send = false) } else row
    }

    // ---- the server

    /** Reads `/auth/me` and saves the latest rights. */
    suspend fun refreshMe(): User? {
        val api = api() ?: return null
        return try {
            val me = api.meOrNull()
            if (me != null) {
                store.saveUser(me)
                rightsNow.value = store.rights()
                if (rightsNow.value.canSee) refusedBy.value = ""
            }
            reachable.value = true
            if (store.expired) store.expired = false
            me
        } catch (e: ApiError) {
            reachable.value = e.status > 0
            if (e.signedOut) store.expired = true
            if (e.refused) {
                refusedBy.value = e.message.orEmpty()
                LiveService.sync(this, false)
            }
            throw e
        }
    }

    /** Sends and fetches. The phone's copy keeps working whatever happens here. */
    suspend fun syncNow() {
        try {
            val api = api() ?: return
            val me = api.meOrNull()
            if (me != null) {
                store.saveUser(me)
                rightsNow.value = store.rights()
                if (!rightsNow.value.canSee) {
                    reachable.value = true
                    refusedBy.value = ""
                    LiveService.sync(this, false)
                    surfaces()
                    return
                }
            }
            withContext(Dispatchers.IO) { sync.run() }
            if (store.expired) store.expired = false
            refusedBy.value = ""
            reachable.value = true
        } catch (e: ApiError) {
            reachable.value = e.status > 0
            if (e.signedOut) store.expired = true
            if (e.refused) {
                refusedBy.value = e.message.orEmpty()
                LiveService.sync(this, false)
            }
            throw e
        } finally {
            withContext(NonCancellable) {
                withContext(Dispatchers.IO) { sync.putAside() }
                surfaces()
            }
        }
    }

    /** Syncs now. What couldn't go out is tried again after 5 s, then 10, up to 15 min, and as soon as there is a network. */
    suspend fun trySync(): Boolean {
        try {
            syncNow()
            tries = 0
            again?.cancel()
            return true
        } catch (e: IOException) {
            val stop = (e as? ApiError)?.let { it.signedOut || it.refused } == true
            if (current.value?.waiting?.value?.isNotEmpty() == true && !stop) {
                SyncWorker.soon(this)
                val pause = Acts.pause(tries++)
                val old = again
                again = appScope.launch { delay(pause); trySync() }
                old?.cancel()
            }
            return false
        }
    }

    /** The widget and the tile. */
    suspend fun surfaces() {
        try {
            NowWidget().updateAll(this)
            PauseTile.refresh(this)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            // The launcher may be away; the widget looks again by itself every half hour.
        }
    }

    /**
     * Reads the live stream for as long as the caller lives, and catches up with one sync each time it is open again. Only one
     * of the screen and "Stay connected" listens at a time; the other waits and takes over.
     */
    suspend fun follow() = listening.withLock {
        var wait = 2_000L
        while (true) {
            val api = api() ?: return@withLock
            if (!canUse()) return@withLock
            try {
                coroutineScope {
                    var job: Job? = null
                    fun soon() {
                        job?.cancel()
                        job = launch {
                            delay(250)          // several changes at once are one sync
                            withContext(NonCancellable) { trySync() }
                        }
                    }
                    fun read(run: Int) = launch { runCatchingApi { live.pull(run) } }
                    api.stream({ launch(Dispatchers.Main) { wait = 2_000L; soon(); live.all.forEach(::read) } }) { event ->
                        val id = (event["id"] as? JsonPrimitive)?.intOrNull
                        val type = event["type"].string().orEmpty()
                        launch(Dispatchers.Main) {
                            if (type.startsWith("run.") && id != null && live.isLooking(id)) read(id)
                            if (type != "run.event" && type != "ping.new") soon()
                        }
                    }
                }
            } catch (e: ApiError) {
                if (e.signedOut) {
                    store.expired = true
                    return@withLock
                }
                if (e.refused) {
                    refusedBy.value = e.message.orEmpty()
                    return@withLock
                }
            } catch (_: IOException) {
            }
            // A stream that broke says little: networks change under it all the time. A real request decides if this is offline.
            trySync()
            if (store.expired || refusedBy.value.isNotEmpty() || !canUse()) return@withLock
            delay(wait)
            wait = (wait * 2).coerceAtMost(60_000L)
        }
    }

    // ---- whose data it is

    /** Signs in and opens the folder of that account on that server. Another account's rows stay in theirs, unsent. */
    suspend fun signIn(server: String, email: String, password: String, device: String, name: String? = null) {
        val door = Api(server, null)
        val session = if (name != null) door.register(name.trim(), email.trim(), password) else door.login(email.trim(), password, device)
        enter(server, session)
    }

    /** Finishes single sign-on after returning from the browser. */
    suspend fun finishSso(server: String, code: String, verifier: String, device: String) {
        enter(server, Api(server, null).finish(code, verifier, device))
    }

    private suspend fun enter(server: String, session: Session) {
        val owner = ownerOf(session.user)
        val was = current.value
        store.saveSession(server, session.token, session.user, owner)
        rightsNow.value = store.rights()
        refusedBy.value = ""
        reachable.value = true
        if (was == null || was.owner != owner) {
            notifier.cancelAll()
            current.value = Book(File(books, owner)).also { withContext(Dispatchers.IO) { it.load() } }
        }
        if (canUse()) {
            startWatching()     // before the first sync, which can take long or be cut off
            trySync()
        } else {
            SyncWorker.cancel(this)
            LiveService.sync(this, false)
            surfaces()
        }
    }

    /** What waits here for other accounts. */
    fun waitingElsewhere(): Int = books.listFiles()?.filter { it.name != store.owner }?.sumOf(Book::waitingIn) ?: 0

    /** Signing out: nothing stays in the shade, and the copy is deleted. Unsent words stay for next time. */
    suspend fun forget() {
        store.clearSession()
        rightsNow.value = store.rights()
        refusedBy.value = ""
        again?.cancel()
        SyncWorker.cancel(this)
        LiveService.sync(this, false)
        val b = current.value
        current.value = null
        live.clear()
        withContext(Dispatchers.IO) { b?.forgetCopy() }
        notifier.cancelAll()
        surfaces()
    }

    companion object {
        suspend fun runCatchingApi(work: suspend () -> Unit) = try { work() } catch (_: ApiError) { }

        /** The server has no id of its own. An account's number with the moment it was made is one in practice, whatever the address. */
        fun ownerOf(u: User): String =
            "${u.id}-" + MessageDigest.getInstance("SHA-256").digest("${u.id}|${u.createdAt}".toByteArray()).take(6).joinToString("") { "%02x".format(it) }
    }
}
