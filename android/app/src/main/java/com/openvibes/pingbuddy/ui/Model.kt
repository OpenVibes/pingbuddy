package com.openvibes.pingbuddy.ui

import android.app.Application
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.viewModelScope
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.PbJson
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Sso
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Plan
import com.openvibes.pingbuddy.logic.Say
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.async
import kotlinx.coroutines.launch

/** The web app's sections, in its order; Settings is behind the menu. */
enum class Tab(val label: String) { Today("Today"), Agents("Agents"), Tasks("Tasks"), Runs("Runs") }

/** The line at the bottom, with at most one thing to do about it. */
class Said(val text: String, val label: String? = null, val act: () -> Unit = {})

class Model(application: Application, private val saved: SavedStateHandle) : AndroidViewModel(application) {
    val app = application as PingBuddyApp
    val book = app.book
    val store get() = app.store

    // ---- where we are; survives Android killing the app
    private var tabNow by mutableStateOf(Tab.entries[saved["tab"] ?: 0])
    var tab: Tab
        get() = tabNow
        set(value) { tabNow = value; saved["tab"] = value.ordinal }

    /** Pages over the tabs: `run:49`, `task:3`, `task:new`, `agent:1`, `settings`, `trash`, `waiting`. */
    val pages = mutableStateListOf<String>().apply { addAll(saved.get<ArrayList<String>>("pages").orEmpty()) }
    fun open(page: String) { if (pages.lastOrNull() != page) pages += page; keepPages() }
    fun back() { pages.removeLastOrNull(); keepPages() }
    /** From a form to what it made: "back" must not lead into the empty form again. */
    fun swap(page: String) { pages.removeLastOrNull(); open(page) }
    private fun keepPages() { saved["pages"] = ArrayList(pages) }

    /** Where a notification, the widget, a shortcut or a test wants to go. */
    fun go(where: String) {
        pages.clear()
        // Text may have been shared into a form that is already open.
        if (where == "task:new") begin(0)
        if (where == "today") tab = Tab.Today
        if (where in setOf("settings", "trash", "waiting") || ':' in where) open(where)
        else Tab.entries.firstOrNull { it.name.lowercase() == where }?.let { tab = it }
        keepPages()
    }

    // ---- what the phone allows, and the account
    var again by mutableStateOf(false)
        private set
    var expired by mutableStateOf(app.store.expired)
        private set
    var canNotify by mutableStateOf(true)
        private set
    var askNotifications by mutableStateOf(false)
        private set
    var isOwner by mutableStateOf(app.store.isOwner)
        private set
    var rights by mutableStateOf(app.rights.value)
        private set
    var signingIn by mutableStateOf(false)
        private set
    var signInError by mutableStateOf("")
    var checking by mutableStateOf(false)
        private set

    fun look() {
        canNotify = app.notifier.allowed()
        expired = store.expired
        rights = app.rights.value
        isOwner = rights.admin
        askNotifications = book.value != null && rights.canSee && !canNotify && !store.askedNotifications
    }

    /** Runs while the app is on the screen. */
    suspend fun watch() {
        look()
        while (true) {
            if (app.api() != null && !store.expired) {
                if (rights.canSee) app.follow() else askAgain()
            }
            look()
            delay(if (expired) 60_000 else if (!rights.canSee) 20_000 else 1_000)
        }
    }

    // ---- words that were typed and not sent
    private val words = mutableStateMapOf<String, String>()
    fun draft(of: String): String = words[of] ?: store.draft(of)
    fun keepDraft(of: String, text: String) { words[of] = text; store.keepDraft(of, text) }

    // ---- what the person does
    var said by mutableStateOf<Said?>(null)
    fun say(text: String, label: String? = null, act: () -> Unit = {}) { said = if (text.isEmpty()) null else Said(text, label, act) }

    private val mine = mutableSetOf<String>()

    init {
        viewModelScope.launch {
            app.outcomes.collect { o ->
                if (!mine.remove(o.row.op)) return@collect
                when (o) {
                    is PingBuddyApp.Outcome.Sent -> o.run?.let { r -> say(Say.made(r), "Open") { if (r.taskId == null && r.agentId != null) open("agent:${r.agentId}") else open("run:${r.id}") } }
                        ?: if (o.row.what == What.Stop) say("Asked the runner to stop it.") else Unit
                    // The reason stands on "Not sent" too, with the words that were typed.
                    is PingBuddyApp.Outcome.No -> say(o.why, "Look") { open("waiting") }
                }
            }
        }
    }

    /** Everything that also works without a connection. */
    fun act(row: Row) {
        mine += row.op
        val why = app.change(row, send = false)
        if (why != null) return say(why)
        say(Say.doing(row))
        deliver(row)
    }

    private fun deliver(row: Row) = app.appScope.launch {
        app.trySync()
        if (book.value?.waiting?.value?.any { it.op == row.op } == true) {
            say(if (row.what.starts) "No connection. It goes out if the server is back within 10 minutes." else "No connection. It is sent when the server can be reached.")
        }
    }

    fun answer(run: Run, title: String, text: String) {
        act(app.acts().answer(run.id, title, text))
        app.notifier.answeredHere(run.id)
        keepDraft("reply:${run.id}", "")
    }

    fun runNow(t: Task) = act(app.acts().runNow(t))
    fun message(a: Agent, text: String) { act(app.acts().message(a, text)); keepDraft("agent:${a.id}", "") }

    /** "Run now?", "Try again", or No. */
    fun settle(op: String, yes: Boolean) {
        val row = app.settle(op, yes) ?: return
        if (yes) { mine += row.op; say(Say.doing(row)); deliver(row) }
    }

    fun takeBack(row: Row) = say(if (book.value?.takeBack(row.op) == true) "Taken back." else "Too late: it may have arrived already.")

    fun checkNow() = viewModelScope.launch {
        val there = app.trySync()
        look()
        if (!there) say(if (expired) "Sign in again first." else "Can't reach the server.")
    }

    /** What only the server can do. */
    fun direct(message: String? = null, work: suspend (Api) -> Unit) {
        val api = app.api() ?: return say("Sign in first.")
        viewModelScope.launch {
            try {
                work(api)
                if (message != null) say(message)
                app.trySync()
                look()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiError) {
                say(if (e.status == 0) "That needs the server, and it can't be reached." else e.message.orEmpty())
            }
        }
    }

    // ---- the task that is being written

    var form by mutableStateOf(Form())
        private set
    private var start = Form()
    val unsaved get() = !form.same(start)
    var saving by mutableStateOf(false)
        private set

    private fun local() = app.now().atZone(app.times().zone).toLocalDateTime()

    /** Opens task [id], or a new one for 0: as it was left, if it was left unsaved. */
    fun begin(id: Int) {
        start = app.view().task(id)?.let { Form.of(it, local()) } ?: Form(id, plan = Plan.fresh(local()))
        val left = store.draft("form:$id").takeIf { it.isNotEmpty() }?.let { runCatching { PbJson.decodeFromString<Form>(it) }.getOrNull() }
        form = left ?: start
        if (id == 0) takeShared()
    }

    private fun takeShared() {
        val words = store.draft(Store.SHARED).ifEmpty { return }
        edit(form.copy(prompt = listOf(form.prompt, words).filter { it.isNotBlank() }.joinToString("\n\n")))
        store.keepDraft(Store.SHARED, "")
    }

    fun edit(f: Form) {
        form = f
        store.keepDraft("form:${f.id}", if (unsaved) PbJson.encodeToString(Form.serializer(), f) else "")
    }

    /** Back to what the server has. */
    fun throwAway() { edit(start) }

    fun newTaskFor(a: Agent) {
        begin(0)
        edit(form.copy(agentId = a.id))
        open("task:new")
    }

    /** Saves the form; with [run] it runs once right after. A new task is made once, also when the answer to the first try got lost. */
    fun save(run: Boolean = false) {
        val api = app.api() ?: return say("Sign in first.")
        form.problem()?.let { return say(it) }
        if (saving) return
        saving = true
        viewModelScope.launch {
            try {
                val f = form
                val task = if (f.id != 0) api.updateTask(f.id, f.body()) else {
                    val there = api.tasks()
                    Form.savedAlready(f, there) ?: run {
                        edit(f.copy(marker = there.maxOfOrNull { it.id } ?: 0))
                        api.createTask(f.body())
                    }
                }
                store.keepDraft("form:${f.id}", "")
                app.trySync()
                start = Form.of(task, local())
                form = start
                if (f.id == 0 && pages.lastOrNull() == "task:new") { if (app.view().task(task.id) != null) swap("task:${task.id}") else back() }
                if (run) runNow(task) else say(if (f.id == 0) "Task made." else "Saved.")
            } catch (e: ApiError) {
                look()
                say(if (e.status == 0) "Not saved: the server can't be reached. What you typed is kept." else e.message.orEmpty())
            } finally {
                saving = false
            }
        }
    }

    fun delete(t: Task) = direct { api ->
        api.deleteTask(t.id)
        pages.remove("task:${t.id}"); keepPages()
        say("Moved “${t.title}” to the trash.", "Undo") { direct("Restored “${t.title}”.") { it.restoreTask(t.id) } }
    }

    // ---- the account

    private val device get() = "${Build.MANUFACTURER} ${Build.MODEL}".trim()

    /** In the model's scope, not the caller's: the sign-in screen closes as soon as the account is there and must not take the rest with it. */
    suspend fun signIn(server: String, email: String, password: String, name: String? = null) = viewModelScope.async {
        app.signIn(server, email, password, device, name)
        afterEnter()
    }.await()

    /** Opens the browser; [backFromBrowser] goes on when the person returns. */
    fun single(server: String): Boolean {
        store.remember(server, store.email)      // also when Android closes the app behind the browser
        return Sso.begin(app, server, device)
    }

    fun backFromBrowser(answer: Sso.Answer?) {
        if (answer == null) {
            signInError = "That sign-in is no longer valid. Try again."
            return
        }
        signInError = ""
        signingIn = true
        viewModelScope.launch {
            try {
                app.finishSso(answer.server, answer.code, answer.verifier, device)
                afterEnter()
            } catch (e: IOException) {
                signInError = e.message.orEmpty()
            } finally {
                signingIn = false
            }
        }
    }

    private fun afterEnter() {
        again = false
        words.clear()
        look()
        if (!rights.canSee) return
        val others = app.waitingElsewhere()
        if (others > 0) say("${count(others, "thing")} wait${if (others == 1) "s" else ""} for another account. They are sent when you sign in there again.")
        // Text shared into the app before anybody was signed in.
        if (store.draft(Store.SHARED).isNotEmpty()) go("task:new")
    }

    /** An admin may have switched something on since: asked when the app opens and now and then, without a word if nobody answers. */
    private suspend fun askAgain() {
        try {
            app.refreshMe()
        } catch (_: IOException) {
            return
        }
        if (!app.rights.value.canSee) return
        app.startWatching()
        app.trySync()
    }

    /** Checks `/auth/me` again while waiting or when nothing is switched on. */
    fun lookAgain() {
        if (checking) return
        checking = true
        viewModelScope.launch {
            try {
                app.refreshMe()
                look()
                if (rights.canSee) {
                    app.startWatching()
                    app.trySync()
                    look()
                }
            } catch (e: IOException) {
                say(e.message.orEmpty())
            } finally {
                checking = false
            }
        }
    }

    /** The sign-in screen again; the copy and what waits stay. */
    fun signInAgain() { again = true }
    fun notNow() { again = false }

    fun signOut(everywhere: Boolean = false) {
        val api = app.api()
        app.appScope.launch {
            try {
                if (everywhere) api?.logoutAll()
            } catch (_: IOException) {
                return@launch say("That needs the server, and it can't be reached.")
            }
            app.forget()
            words.clear()
            pages.clear(); keepPages()
            tab = Tab.Today
            look()
            try {
                if (!everywhere) api?.logout()
            } catch (_: IOException) {
                // The session ends by itself after a month without use.
            }
        }
    }

    companion object { fun count(n: Int, what: String) = "$n $what${if (n == 1) "" else "s"}" }
}
