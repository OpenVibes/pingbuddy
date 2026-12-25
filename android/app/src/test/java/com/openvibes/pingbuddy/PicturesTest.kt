package com.openvibes.pingbuddy

import android.appwidget.AppWidgetHostView
import android.widget.FrameLayout
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.appwidget.ExperimentalGlanceRemoteViewsApi
import androidx.glance.appwidget.compose
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.widget.NowWidget
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** Every screen from the demo's real answers. Look at them in `app/build/shots`; nothing here compares pixels, but every screen is checked for taps and names. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(application = TestApp::class, sdk = [35])
abstract class Pictures(private val set: String) {
    private val report = "### The disk\n\n**88 %** used, it was 71 % yesterday. Two folders grew:\n\n| Folder | Now | Yesterday |\n|---|---|---|\n| `logs` | 42 GB | 6 GB |\n| `cache` | 12 GB | 11 GB |\n\n1. One service writes the same error over and over.\n2. Its log isn't rotated.\n\n```\nERROR retry 48812: no such table: runs_old\n```"

    @Test fun `with the server`() {
        Demo.needed()
        val s = Screens(set)
        Demo.alone {
            s.open { _, m ->
                s.shot("signin"); s.check("signin")
                s.signIn()
                m.look()
                val api = m.app.api()!!
                val runner = Runner(api)
                fun task(title: String) = m.app.view().tasks.first { it.title == title }
                fun agent(slug: String) = m.app.view().agents.first { it.slug == slug }
                fun start(title: String): Run = runBlocking { api.send("POST", "/tasks/${task(title).id}/run", kotlinx.serialization.json.JsonObject(emptyMap()))!! }

                // One that goes, one that just finished, and the demo's own open questions.
                val done = start("Server health")
                runner.takeRun(done.id).run {
                    says("info" to "codex started", "say" to "I'll look at the **disk** first.", "tool" to "Bash: df -h /", "tool_result" to "Filesystem  Size  Used Avail Use%\n/dev/disk1  500G  440G   60G  88%", "tool" to "Bash: du -sh ~/logs ~/cache")
                    ends("$report\n\nPINGBUDDY: notify")
                }
                val going = start("Morning brief")
                val run = runner.takeRun(going.id).apply { says("info" to "claude started", "tool" to "Read: NOTES.md", "tool_result" to "Yesterday: 3 issues closed.", "say" to "The notes are read. Now the calendar.", "tool" to "Read: calendar.ics") }
                s.sync()

                try {
                    fun page(where: String, name: String = where, vararg scrolls: Int) {
                        m.go(where); m.said = null
                        s.settle(500)
                        s.shot(name); s.check(name)
                        scrolls.forEachIndexed { i, dp -> s.scroll(dp); s.shot("$name-${i + 2}"); s.check("$name-${i + 2}") }
                    }
                    page("today", "today", 640, 700)
                    page("tasks", "tasks", 640)
                    page("agents")
                    page("runs")
                    s.tapText("Filter"); s.shot("runs-filter"); s.check("runs-filter")
                    page("run:${going.id}", "run-live")
                    m.go("run:${done.id}"); s.settle(500)
                    s.tapText("Continue"); s.shot("run-continue"); s.check("run-continue")
                    m.go("runs"); s.settle(200)
                    page("run:${done.id}", "run-done", 560, 700)
                    val asks = m.app.view().today.needsYou.first { it.taskTitle == "Post ideas" }
                    page("run:${asks.id}", "run-asks", 640)
                    page("agent:${agent("trader").id}", "agent")
                    s.tapText("Profile"); s.shot("agent-profile"); s.check("agent-profile")
                    s.scroll(700); s.shot("agent-profile-2"); s.check("agent-profile-2")
                    page("agent:${agent("paper-watcher").id}", "agent-2")
                    page("task:new", "new", 620, 700, 700)
                    m.go("tasks"); s.settle(200); m.go("task:new"); s.settle()
                    s.tapText("Server health"); s.settle(900); s.shot("new-filled")
                    page("task:${task("Paper watch").id}", "task", 560, 700, 800)
                    m.edit(m.form.copy(plan = m.form.plan.copy(kind = "weekly", times = listOf("08:30", "17:00"))))
                    page("task:${task("Paper watch").id}", "task-weekly", 560)
                    m.throwAway()
                    m.go("tasks"); s.settle(200)
                    m.go("task:new"); m.edit(m.form.copy(title = "Once", prompt = "x", plan = m.form.plan.copy(kind = "once", date = "2026-12-28", time = "09:30")))
                    s.settle(); s.scroll(500); s.shot("new-once"); s.check("new-once")
                    s.tapText("09:30"); s.shot("pick-time"); s.check("pick-time")
                    m.go("tasks"); s.settle(200); m.go("task:new"); s.settle(); s.scroll(500)
                    s.tapText("Mon 28 Dec 2026"); s.shot("pick-date")
                    m.throwAway()
                    page("settings", "settings", 700, 700)
                    page("trash")
                    m.go("today"); s.tapText("Menu"); s.shot("menu"); s.check("menu")
                } finally {
                    run.ends("Nothing new.\n\nPINGBUDDY: quiet")
                }
            }
        }
    }

    @Test fun `an address on the open internet`() {
        val s = Screens(set)
        s.app.getSharedPreferences("pingbuddy", 0).edit().putString("server", "http://pingbuddy.example.com").commit()
        s.open { _, _ -> s.shot("signin-public") }
    }

    @OptIn(ExperimentalGlanceRemoteViewsApi::class)
    @Test fun `without the server`() {
        Demo.needed()
        val s = Screens(set)
        s.open { a, m ->
            Demo.alone { s.signIn(); s.until { !m.app.view().isEmpty } }
            s.unplug()
            m.look()
            val c = m.app.view()
            m.go("today"); s.shot("offline"); s.check("offline")
            m.runNow(c.tasks.first())
            s.settle(600); s.shot("offline-run-now")
            val book = m.book.value!!
            val late = m.app.acts().runNow(c.tasks[1])
            book.add(late); book.ask(late.op)
            val no = m.app.acts().answer(1, "Trader", "Keep the list as it is, please, and tell me when the first one moves.")
            book.add(no); book.drop(no.op, "This question was already answered.")
            m.said = null
            s.shot("late"); s.check("late")
            m.go("waiting"); s.shot("waiting"); s.check("waiting")
            m.go("runs"); s.shot("offline-runs")
            m.go("run:${c.today.recent.first().id}"); s.shot("offline-run"); s.check("offline-run")
            m.go("task:new"); s.shot("offline-new")
            val views = runBlocking { NowWidget().compose(a, size = DpSize(280.dp, 260.dp)) }
            // Android fills the list of a widget only inside its own widget frame.
            val frame = AppWidgetHostView(a).apply { addView(views.apply(a, this)) }
            a.setContentView(FrameLayout(a).apply { addView(frame, 560, 520) })
            s.shot("widget")
            assertTrue(m.app.notifier.allowed())
        }
    }
}

@Config(qualifiers = "w360dp-h780dp-night-xhdpi") class SmallTest : Pictures("360")
@Config(qualifiers = "w412dp-h915dp-night-xhdpi") class LargeTest : Pictures("412")
@Config(qualifiers = "w360dp-h780dp-night-xhdpi", fontScale = 1.3f) class BigFontTest : Pictures("360-font130")
