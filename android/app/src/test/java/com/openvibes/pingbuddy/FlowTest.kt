package com.openvibes.pingbuddy

import androidx.work.WorkManager
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.ui.Tab
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** What a person does, through the real screens and against the real server. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(application = TestApp::class, sdk = [35], qualifiers = "w360dp-h780dp-night-xhdpi")
class FlowTest {
    @Test fun `answer in one tap, then make, change, delete and restore a task`() {
        Demo.needed()
        Demo.alone {
            val s = Screens("flow")
            // Shared before anybody was signed in.
            s.app.store.keepDraft(Store.SHARED, "Look at https://example.com/a")
            s.open { a, m ->
                val ring = android.Manifest.permission.POST_NOTIFICATIONS
                shadowOf(s.app).denyPermissions(ring)
                assertFalse(m.askNotifications)
                // Through the form itself: it closes in the middle of signing in, and what comes after must still happen.
                s.type("Server address", Demo.address); s.type("Email", Demo.EMAIL); s.type("Password", Demo.PASSWORD)
                s.tapText("Sign in")
                s.until { m.askNotifications }
                assertEquals("the check every 15 minutes", 1, WorkManager.getInstance(s.app).getWorkInfosForUniqueWork("pingbuddy-sync").get().count { !it.state.isFinished })
                assertEquals("what was shared before signing in opens by itself", "task:new", m.pages.lastOrNull())
                shadowOf(s.app).grantPermissions(ring)
                m.look()
                assertFalse(m.askNotifications)
                val api = m.app.api()!!
                val runner = Runner(api)
                fun server() = runBlocking { api.tasks() }

                // A new question, answered from Today with one of its own answers.
                val made = runBlocking { api.send("POST", "/tasks/${m.app.view().tasks.first { it.title == "Weekly cleanup" }.id}/run", kotlinx.serialization.json.JsonObject(emptyMap()))!! }
                runner.takeRun(made.id).ends("Looked.\n\nPINGBUDDY: ask Shall I remove the empty ones, or keep them all?")
                s.sync()
                m.go("today")
                s.tapText("Remove the empty ones")
                s.until { runBlocking { api.run(made.id).run.reply } == "Remove the empty ones" }
                s.until { m.app.view().today.needsYou.none { it.id == made.id } }
                val next = m.app.view().today.running.first { it.parentRunId == made.id }
                runner.takeRun(next.id).ends("Removed.\n\nPINGBUDDY: quiet")

                // The shared text is the prompt of a new task.
                m.go("task:new")
                s.settle(200)
                assertEquals("Look at https://example.com/a", m.form.prompt)
                assertEquals("", s.app.store.draft(Store.SHARED))
                m.save()
                assertEquals("Give the task a title.", m.said!!.text)
                m.edit(m.form.copy(title = "Read later"))
                assertTrue(m.unsaved)
                val before = server().size
                m.save(); m.save()
                s.until { m.pages.lastOrNull().let { it != null && it != "task:new" } }
                val task = server().single { it.title == "Read later" }
                assertEquals("two taps on Save, one task", before + 1, server().size)
                assertEquals("task:${task.id}", m.pages.last())
                assertFalse(m.unsaved)
                s.settle(300)

                m.edit(m.form.copy(title = "Read on Sunday"))
                assertTrue("the words outlive the app being killed", "Read on Sunday" in s.app.store.draft("form:${task.id}"))
                m.save()
                s.until { !m.saving }
                assertEquals("Read on Sunday" to false, m.form.title to m.unsaved)
                assertEquals("", s.app.store.draft("form:${task.id}"))

                s.tapText("Delete this task")
                s.tapText("Keep it")
                assertTrue(server().any { it.id == task.id })
                s.tapText("Delete this task")
                s.settle(200)
                m.delete(task)
                s.until { m.pages.isEmpty() && server().none { it.id == task.id } }
                s.until { m.said?.label == "Undo" }
                m.said!!.act()
                s.until { server().any { it.id == task.id } }
                runBlocking { api.deleteTask(task.id) }

                // Back: from a page to its tab, from a tab to Today, from Today out of the app.
                m.go("agents"); m.open("agent:1"); s.settle(200)
                a.onBackPressedDispatcher.onBackPressed(); s.settle(200)
                assertNull(m.pages.lastOrNull())
                assertEquals(Tab.Agents, m.tab)
                a.onBackPressedDispatcher.onBackPressed(); s.settle(200)
                assertEquals(Tab.Today, m.tab)
                assertFalse(a.isFinishing)
            }
        }
    }
}
