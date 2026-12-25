package com.openvibes.pingbuddy

import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Book
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Event
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Sync
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.Transcript
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Acts
import com.openvibes.pingbuddy.logic.Item
import java.io.File
import java.time.Instant
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The outbox against a small server that says yes, no, "not now", or nothing. */
class SyncTest {
    @get:Rule val tmp = TemporaryFolder()
    private val asked = mutableListOf<String>()
    private var reply: (String) -> Pair<Int, String>? = { null }
    private val server = MockWebServer().apply {
        dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val line = "${request.method} ${request.requestUrl!!.encodedPath.removePrefix("/api/v1")}"
                synchronized(asked) { asked += line }
                val (code, body) = reply(line) ?: (200 to if (line == "GET /today") """{"now":"2026-12-25T10:00:00Z"}""" else "{}")
                return if (code == 0) MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST) else MockResponse().setResponseCode(code).setBody(body)
            }
        }
        start()
    }
    private var now = Instant.parse("2026-12-25T10:00:00Z")
    private val acts get() = Acts(now)
    private val book by lazy { Book(File(tmp.root, "1-a")) }
    private val said = mutableListOf<String>()
    private val sync by lazy {
        Sync({ book }, { Api("http://127.0.0.1:${server.port}", "t") }, { now }, object : Sync.Teller {
            override fun sent(row: Row, run: Run?) { said += "sent ${row.what} ${run?.id}" }
            override fun refused(row: Row, why: String) { said += "refused ${row.what}: $why" }
            override fun old(row: Row) { said += "old ${row.what}" }
            override suspend fun news(items: List<Item>, copy: Copy) { items.forEach { said += "${it.kind} ${it.run.id}" } }
        })
    }
    private fun run(): ApiError? = runBlocking { try { sync.run(); null } catch (e: ApiError) { e } }
    private fun sent(path: String) = asked.count { it == "POST $path" }

    @After fun stop() = server.shutdown()

    @Test fun `in order, then a new copy`() {
        book.add(acts.answer(3, "T", "Yes"))
        book.add(acts.pause(Task(1, "T"), true))
        book.add(acts.pauseAll(true))
        assertNull(run())
        assertEquals(listOf("POST /runs/3/reply", "POST /tasks/1/pause", "PATCH /settings"), asked.take(3))
        assertEquals(setOf("GET /today", "GET /tasks", "GET /agents", "GET /runs"), asked.drop(3).toSet())
        assertTrue(book.waiting.value.isEmpty() && !book.view.value.today.paused)
    }

    @Test fun `a run whose answer was lost and arrived is not asked for again`() {
        book.add(acts.runNow(Task(1, "T")))
        reply = { when (it) { "GET /runs" -> 200 to """{"runs":[{"id":9,"trigger":"schedule"}]}"""; "POST /tasks/1/run" -> 0 to ""; else -> null } }
        assertEquals(0, run()!!.status)
        assertEquals(9, book.waiting.value.single().marker)
        reply = { if (it == "GET /runs") 200 to """{"runs":[{"id":10,"trigger":"manual"},{"id":9,"trigger":"schedule"}]}""" else null }
        assertNull(run())
        assertEquals(1, sent("/tasks/1/run"))
        assertEquals(listOf("sent Run 10"), said)
    }

    @Test fun `a run that never arrived is sent again, once`() {
        book.add(acts.runNow(Task(1, "T")))
        reply = { when (it) { "GET /runs" -> 200 to """{"runs":[{"id":9}]}"""; "POST /tasks/1/run" -> 503 to "{}"; else -> null } }
        assertEquals(503, run()!!.status)
        reply = { when (it) { "GET /runs" -> 200 to """{"runs":[{"id":9}]}"""; "POST /tasks/1/run" -> 200 to """{"id":10,"task_id":1,"task_title":"T","trigger":"manual"}"""; else -> null } }
        assertNull(run())
        assertEquals(2, sent("/tasks/1/run"))
        assertEquals(listOf("sent Run 10"), said)
    }

    @Test fun `asked for eleven minutes ago, it asks instead of starting`() {
        book.add(acts.runNow(Task(1, "T")))
        book.add(acts.answer(3, "T", "Yes"))
        now = now.plusSeconds(660)
        assertNull(run())
        assertEquals(0, sent("/tasks/1/run"))
        assertEquals("the answer still goes", 1, sent("/runs/3/reply"))
        assertEquals(listOf("old Run", "sent Answer null"), said)
        assertEquals(What.Run, book.old.value.single().what)
        val row = book.settle(book.old.value.single().op)!!
        assertTrue(book.old.value.isEmpty())
        book.add(acts.again(row))
        assertNull(run())
        assertEquals(1, sent("/tasks/1/run"))
    }

    @Test fun `without a server it is put aside too, unless it may have arrived`() {
        book.add(acts.runNow(Task(1, "T")))
        val out = acts.runNow(Task(2, "U")).copy(tried = true, marker = 4)
        book.add(out)
        now = now.plusSeconds(660)
        sync.putAside()
        assertEquals(listOf(1), book.old.value.map { it.target })
        assertEquals(listOf(out), book.waiting.value)
    }

    @Test fun `an answer that arrived is not an error the second time`() {
        book.add(acts.answer(3, "T", "Yes"))
        reply = { if (it == "POST /runs/3/reply") 0 to "" else null }
        run()
        reply = { when (it) { "POST /runs/3/reply" -> 409 to """{"detail":"This question was already answered."}"""; "GET /runs/3" -> 200 to """{"run":{"id":3,"reply":"Yes"}}"""; else -> null } }
        assertNull(run())
        assertEquals(1, sent("/runs/3/reply"))
        assertTrue(book.refused.value.isEmpty() && book.waiting.value.isEmpty())
    }

    @Test fun `answered by somebody else first, the words stay with the reason`() {
        book.add(acts.answer(3, "T", "Yes"))
        book.add(acts.message(Agent(2, name = "Trader"), "Hi"))
        reply = { when (it) { "POST /runs/3/reply" -> 409 to """{"detail":"This question was already answered."}"""; "GET /runs" -> 200 to """{"runs":[]}"""; else -> null } }
        assertNull(run())
        assertEquals("This question was already answered.", book.refused.value.single().why)
        assertEquals("Yes", book.refused.value.single().row.text)
        assertEquals("what follows still goes", 1, sent("/agents/2/message"))
    }

    @Test fun `stopping what has ended by itself is no news`() {
        book.add(acts.stop(3, "T"))
        reply = { if (it == "POST /runs/3/stop") 409 to """{"detail":"This run isn't going."}""" else null }
        assertNull(run())
        assertTrue(book.refused.value.isEmpty() && book.waiting.value.isEmpty() && said.isEmpty())
    }

    @Test fun `signed out or unwell, everything stays in order`() {
        for (code in listOf(401, 500, 503, 429, 0)) {
            asked.clear()
            book.add(acts.pause(Task(1, "T"), true))
            book.add(acts.answer(3, "T", "Yes"))
            reply = { if (it == "POST /tasks/1/pause") code to """{"detail":"busy"}""" else null }
            assertEquals(code, run()!!.status)
            assertEquals("$code", 0, sent("/runs/3/reply"))
            assertEquals(2, book.waiting.value.size)
            reply = { null }
            assertNull(run())
            assertTrue(book.waiting.value.isEmpty())
        }
    }

    @Test fun `a row stays on top of the copy until a copy knows it`() {
        val today = """{"now":"2026-12-25T10:00:00Z","needs_you":[{"id":3,"task_id":1,"status":"needs_you"}]}"""
        reply = { if (it == "GET /today") 200 to today else null }
        run()
        book.add(acts.answer(3, "T", "Yes"))
        assertTrue(book.view.value.today.needsYou.isEmpty())
        reply = { if (it == "GET /tasks") 500 to "{}" else if (it == "GET /today") 200 to today else null }
        run()
        assertTrue("sent, but the copy is the old one", book.waiting.value.isEmpty() && book.view.value.today.needsYou.isEmpty())
    }

    @Test fun `everything outlives the app being killed`() {
        val row = acts.runNow(Task(1, "T"))
        book.add(row)
        book.add(acts.answer(3, "T", "No thanks"))
        book.keep(Transcript(Run(5), events = listOf(Event(1, text = "hello"))))
        val again = Book(book.dir)
        assertEquals(listOf(row.op), again.waiting.value.take(1).map { it.op })
        assertEquals("No thanks", again.waiting.value[1].text)
        assertEquals("hello", again.transcript(5)!!.events.single().text)
        book.forgetCopy()
        val out = Book(book.dir)
        assertNull("signed out: no copy left", out.transcript(5))
        assertEquals("what wasn't sent stays", 2, out.waiting.value.size)
    }

    @Test fun `pause and resume in turn is one wish, and what went out can't be taken back`() {
        val t = Task(1, "T")
        book.add(acts.pause(t, true)); book.add(acts.pause(t, false)); book.add(acts.pause(t, true))
        assertEquals(What.Pause, book.waiting.value.single().what)
        val run = acts.runNow(t)
        book.add(run)
        assertTrue(book.takeBack(run.op))
        book.add(run.copy(tried = true))
        assertTrue(!book.takeBack(run.op))
    }

    @Test fun `news are told before they are ticked off, and only once`() {
        run()
        reply = { when (it) {
            "GET /today" -> 200 to """{"now":"2026-12-25T10:05:00Z","needs_you":[{"id":3,"task_id":1,"status":"needs_you","finished_at":"2026-12-25T10:03:00Z"}],"recent":[{"id":4,"task_id":1,"status":"failed","finished_at":"2026-12-25T10:04:00Z"}]}"""
            "GET /tasks" -> 200 to """{"tasks":[{"id":1,"title":"T","notify":"failure"}]}"""
            else -> null
        } }
        run(); run()
        assertEquals(listOf("Needs 3", "Failed 4"), said)
    }
}
