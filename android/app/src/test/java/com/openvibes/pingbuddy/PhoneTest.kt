package com.openvibes.pingbuddy

import android.app.Application
import android.app.Notification
import android.app.NotificationManager
import android.app.RemoteInput
import android.content.Intent
import android.os.Bundle
import android.os.Looper
import android.service.quicksettings.Tile
import androidx.test.core.app.ApplicationProvider
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.service.Notifier
import com.openvibes.pingbuddy.service.PauseTile
import com.openvibes.pingbuddy.ui.ShareActivity
import java.time.Instant
import kotlinx.coroutines.async
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

/** The parts that only exist on a phone: notifications and their buttons, the tile, the share sheet, two accounts. The server is a small stand-in. */
@RunWith(RobolectricTestRunner::class)
@Config(application = TestApp::class, sdk = [35])
class PhoneTest {
    private val app = ApplicationProvider.getApplicationContext<Application>() as TestApp
    private val shade = app.getSystemService(NotificationManager::class.java)
    private val asked = java.util.Collections.synchronizedList(mutableListOf<String>())
    private var down = false
    private var needs = ""
    private var recent = ""
    private var paused = false
    private var clock = 0
    private var runs = ""

    private fun question(id: Int, words: String, agent: Boolean = false) =
        """{"id":$id,"number":$id,"status":"needs_you","finished_at":"2026-12-25T10:03:00Z","question":"$words",${if (agent) "\"agent_id\":2,\"trigger\":\"message\"" else "\"task_id\":1,\"task_title\":\"Post ideas\",\"trigger\":\"schedule\""}}"""
    private fun ended(id: Int, status: String, text: String) =
        """{"id":$id,"number":$id,"status":"$status","finished_at":"2026-12-25T10:04:00Z","task_id":1,"task_title":"Post ideas","trigger":"schedule","notify":"notify","summary":"$text","result":"$text","error":"${if (status == "failed") text else ""}"}"""

    private val server = MockWebServer().apply {
        dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val path = request.requestUrl!!.encodedPath.removePrefix("/api/v1")
                if (down) return MockResponse().setResponseCode(503).setBody("{}")
                val body = request.body.readUtf8()
                val who = request.getHeader("Authorization")?.removePrefix("Bearer ").orEmpty()
                asked += "$who ${request.method} $path $body"
                if (path.endsWith("/settings")) paused = "true" in body
                if (path.endsWith("/reply") && request.method == "POST") needs = ""
                return MockResponse().setBody(when {
                    path == "/auth/login" -> if ("bo@" in body) """{"token":"bo","user":{"id":2,"email":"bo@example.com","role":"member","created_at":"b"}}""" else """{"token":"ann","user":{"id":1,"email":"ann@example.com","role":"owner","created_at":"a"}}"""
                    path == "/today" -> """{"now":"2026-12-25T10:0${clock++ % 10}:00Z","paused":$paused,"needs_you":[$needs],"recent":[$recent]}"""
                    path == "/tasks" -> """{"tasks":[{"id":1,"title":"Post ideas","notify":"result"}]}"""
                    path == "/agents" -> """{"agents":[{"id":2,"name":"Trader","enabled":true}]}"""
                    Regex("/runs/\\d+").matches(path) -> """{"run":{"id":${path.substringAfterLast('/')},"task_id":1}}"""
                    path == "/runs" -> """{"runs":[$runs]}"""
                    else -> "{}"
                })
            }
        }
        start()
    }

    @Before fun phone() {
        TestApp.clock = Instant.parse("2026-12-25T10:05:00Z")
        shadowOf(app).grantPermissions(android.Manifest.permission.POST_NOTIFICATIONS)
    }

    @After fun stop() { TestApp.clock = null; server.shutdown() }

    private fun until(what: String, done: () -> Boolean) {
        val end = System.nanoTime() + 10_000_000_000
        while (!done()) {
            assertTrue("never: $what; asked $asked", System.nanoTime() < end)
            shadowOf(Looper.getMainLooper()).idle()
            Thread.sleep(3)
        }
    }

    private fun rest(millis: Long = 300) {
        val end = System.nanoTime() + millis * 1_000_000
        while (System.nanoTime() < end) { shadowOf(Looper.getMainLooper()).idle(); Thread.sleep(3) }
    }

    private fun wait(work: suspend () -> Unit) {
        val job = app.appScope.async { work() }
        until("done") { job.isCompleted }
        job.getCompletionExceptionOrNull()?.let { throw it }
        rest(60)
    }

    private fun signIn(name: String) = wait { app.signIn("http://127.0.0.1:${server.port}", "$name@example.com", "password", "Test") }
    private fun sync() = wait { app.trySync() }
    private fun up(channel: String) = shade.activeNotifications.map { it.notification }.filter { it.channelId == channel && it.flags and Notification.FLAG_GROUP_SUMMARY == 0 }
    private fun Notification.title() = extras.getCharSequence(Notification.EXTRA_TITLE).toString()
    private fun Notification.words() = extras.getCharSequence(Notification.EXTRA_TEXT).toString()
    private fun sent(path: String) = asked.filter { " POST $path" in it }

    private fun tap(a: Notification.Action, typed: String? = null) {
        val fill = Intent()
        if (typed != null) RemoteInput.addResultsToIntent(a.remoteInputs, fill, Bundle().apply { putCharSequence(Notifier.WORDS, typed) })
        a.actionIntent.send(app, 0, fill)
        rest(200)
    }

    @Test fun `a question rings with its answers and Reply, and one tap answers it`() {
        signIn("ann")
        needs = question(49, "Shall I draft the post today, or wait for the numbers?")
        sync()
        val n = up(Notifier.NEEDS).single()
        assertEquals("Post ideas needs you", n.title())
        assertEquals(listOf("Draft the post today", "Wait for the numbers", "Reply"), n.actions.map { it.title.toString() })
        assertEquals(NotificationManager.IMPORTANCE_HIGH, shade.getNotificationChannel(Notifier.NEEDS).importance)
        assertTrue("asks for the lock screen first", n.actions.all { it.isAuthenticationRequired })
        assertEquals("it stays until it is answered", 0, n.flags and Notification.FLAG_AUTO_CANCEL)
        tap(n.actions[1])
        until("sent") { sent("/runs/49/reply").isNotEmpty() }
        rest()
        assertTrue(sent("/runs/49/reply").single().endsWith("""{"text":"Wait for the numbers"}"""))
        assertTrue("no question left", up(Notifier.NEEDS).none { it.title().endsWith("needs you") })
        sync(); sync()
        assertEquals(1, sent("/runs/49/reply").size)
    }

    @Test fun `typed into the notification without a server, it waits and goes out once`() {
        signIn("ann")
        needs = question(49, "What should the title be?")
        sync()
        val n = up(Notifier.NEEDS).single()
        assertEquals(listOf("Reply"), n.actions.map { it.title.toString() })
        down = true
        tap(n.actions.single(), "  Small steps ")
        until("it says so") { up(Notifier.NEEDS).any { it.title().contains("when your server can be reached") } }
        assertEquals("Small steps", up(Notifier.NEEDS).single().words())
        assertEquals("Small steps", app.book.value!!.waiting.value.single().text)
        down = false
        sync()
        assertEquals(1, sent("/runs/49/reply").size)
        assertTrue(app.book.value!!.waiting.value.isEmpty())
    }

    @Test fun `answered elsewhere, it disappears`() {
        signIn("ann")
        needs = question(49, "Shall I go on?") + "," + question(50, "Shall I look?", agent = true)
        sync()
        assertEquals(setOf("Post ideas needs you", "Trader needs you"), up(Notifier.NEEDS).map { it.title() }.toSet())
        needs = question(50, "Shall I look?", agent = true)
        sync()
        assertEquals(listOf("Trader needs you"), up(Notifier.NEEDS).map { it.title() })
        needs = ""
        sync()
        assertTrue(shade.activeNotifications.isEmpty())
    }

    @Test fun `failed and finished come silently, once, and not again after being swiped away`() {
        signIn("ann")
        recent = ended(51, "failed", "No connection") + "," + ended(52, "done", "Three **ideas**")
        sync()
        assertEquals("Post ideas failed", up(Notifier.FAILED).single().title())
        assertEquals("Three ideas", up(Notifier.FINISHED).single().words())
        for (c in listOf(Notifier.FAILED, Notifier.FINISHED)) assertEquals(NotificationManager.IMPORTANCE_LOW, shade.getNotificationChannel(c).importance)
        shade.cancelAll()
        sync(); sync()
        assertTrue(shade.activeNotifications.isEmpty())
    }

    @Test fun `what was there before signing in doesn't ring`() {
        needs = question(49, "Shall I go on?")
        recent = ended(51, "failed", "No connection")
        signIn("ann")
        sync()
        assertTrue(shade.activeNotifications.isEmpty())
    }

    @Test fun `Try again on a failure runs it once`() {
        signIn("ann")
        recent = ended(51, "failed", "No connection")
        sync()
        tap(up(Notifier.FAILED).single().actions.single())
        until("retried") { sent("/runs/51/retry").isNotEmpty() }
        rest()
        assertEquals(1, sent("/runs/51/retry").size)
        assertTrue(up(Notifier.FAILED).isEmpty())
    }

    @Test fun `Run now eleven minutes offline asks, and only Run now starts it`() {
        signIn("ann")
        val task = app.view().tasks.single()
        for (yes in listOf(false, true)) {
            asked.clear()
            down = true
            app.change(app.acts().runNow(task))
            rest()
            TestApp.clock = TestApp.clock!!.plusSeconds(660)
            down = false
            sync()
            assertTrue(sent("/tasks/1/run").isEmpty())
            val n = up(Notifier.LATER).single()
            assertEquals("Run “Post ideas” now?", n.title())
            assertEquals(listOf("Run now", "No"), n.actions.map { it.title.toString() })
            tap(n.actions[if (yes) 0 else 1])
            rest()
            assertEquals(if (yes) 1 else 0, sent("/tasks/1/run").size)
            assertTrue(up(Notifier.LATER).isEmpty() && app.book.value!!.old.value.isEmpty())
        }
    }

    @Test fun `refused by the server, it says why and keeps the words`() {
        signIn("ann")
        val book = app.book.value!!
        val row = app.acts().answer(49, "Post ideas", "Yes")
        book.add(row); book.drop(row.op, "This question was already answered.")
        app.notifier.refused(row, "This question was already answered.")
        assertEquals("This question was already answered.", up(Notifier.LATER).single().words())
        assertEquals("Yes", book.refused.value.single().row.text)
    }

    @Test fun `the tile pauses everything, and says what is so`() {
        signIn("ann")
        val tile = Robolectric.setupService(PauseTile::class.java)
        tile.onStartListening(); rest()
        assertEquals(Tile.STATE_INACTIVE, tile.qsTile.state)
        tile.onClick(); rest()
        assertEquals(Tile.STATE_ACTIVE, tile.qsTile.state)
        assertTrue(asked.any { it.endsWith("""PATCH /settings {"paused":true}""") })
        tile.onClick(); rest()
        assertTrue(asked.any { it.endsWith("""PATCH /settings {"paused":false}""") })
        assertEquals(Tile.STATE_INACTIVE, tile.qsTile.state)
    }

    @Test fun `only the owner can pause everything`() {
        signIn("bo")
        val tile = Robolectric.setupService(PauseTile::class.java)
        tile.onStartListening(); rest()
        assertEquals(Tile.STATE_UNAVAILABLE, tile.qsTile.state)
        tile.onClick(); rest()
        assertTrue(asked.none { "/settings" in it })
    }

    @Test fun `shared text waits for the form, also while signed out, and nothing is sent`() {
        val text = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_SUBJECT, "A paper").putExtra(Intent.EXTRA_TEXT, "Read https://example.com/a")
        Robolectric.buildActivity(ShareActivity::class.java, text).create()
        assertEquals("A paper\nRead https://example.com/a", app.store.draft(Store.SHARED))
        val next = shadowOf(app).nextStartedActivity
        assertEquals("task:new", next.getStringExtra(MainActivity.EXTRA_OPEN))
        assertTrue(asked.isEmpty())
        assertEquals("Hello there", ShareActivity.words(Intent().putExtra(Intent.EXTRA_SUBJECT, "Hello").putExtra(Intent.EXTRA_TEXT, "Hello there")))
    }

    @Test fun `another account never sees or sends the first one's things`() {
        signIn("ann")
        needs = question(49, "Shall I go on?")
        sync()
        down = true
        app.change(app.acts().answer(49, "Post ideas", "Yes"))
        rest()
        wait { app.forget() }
        assertTrue(shade.activeNotifications.isEmpty() && app.view().isEmpty)
        assertNull(app.api())
        down = false; needs = ""
        signIn("bo")
        assertEquals(1, app.waitingElsewhere())
        sync()
        assertTrue(sent("/runs/49/reply").isEmpty())
        wait { app.forget() }
        signIn("ann")
        assertEquals(1, sent("/runs/49/reply").size)
        assertTrue(sent("/runs/49/reply").single().startsWith("ann "))
    }

    @Test fun `the token is locked away and gone after signing out`() {
        signIn("ann")
        assertNotNull(app.api())
        wait { app.forget() }
        val left = app.getSharedPreferences("pingbuddy", 0).all
        assertFalse(left.toString(), left.keys.any { it in setOf("token", "owner", "name") })
        assertEquals("ann@example.com", app.store.email)
        assertEquals("Sign in to PingBuddy first.", app.change(app.acts().runNow(Task(1))))
    }
}
