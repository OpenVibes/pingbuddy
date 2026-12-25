package com.openvibes.pingbuddy

import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Book
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Live
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Sync
import com.openvibes.pingbuddy.logic.Acts
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Item
import com.openvibes.pingbuddy.logic.Kind
import com.openvibes.pingbuddy.logic.Plan
import com.openvibes.pingbuddy.logic.Starter
import java.time.Instant
import java.time.LocalDateTime
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

/** The app's own client, outbox and copy against a real PingBuddy server with the demo's data. */
class LiveTest {
    @get:Rule val tmp = TemporaryFolder()
    @Before fun server() = Demo.needed()

    private class Phone(val api: Api, val book: Book) {
        val made = mutableListOf<Run?>()
        val no = mutableListOf<String>()
        val rang = mutableListOf<Pair<Kind, Int>>()
        private val sync = Sync({ book }, { api }, Instant::now, object : Sync.Teller {
            override fun sent(row: Row, run: Run?) { made += run }
            override fun refused(row: Row, why: String) { no += why }
            override suspend fun news(items: List<Item>, copy: Copy) { items.forEach { rang += it.kind to it.run.id } }
        })
        suspend fun run() = sync.run()
        val view get() = book.view.value
        val acts get() = Acts(Instant.now())
        suspend fun send(row: Row): Run? { made.clear(); book.add(row); run(); return made.firstOrNull() }
        fun task(title: String) = view.tasks.first { it.title == title }
        fun agent(slug: String) = view.agents.first { it.slug == slug }
    }

    private suspend fun phone(name: String): Phone {
        val session = Api(Demo.address, null).login(Demo.EMAIL, Demo.PASSWORD, name)
        return Phone(Api(Demo.address, session.token), Book(tmp.newFolder(name).resolve("book"))).also { it.run() }
    }

    private fun live(work: suspend () -> Unit) = Demo.alone { runBlocking { withTimeout(90_000) { work() } } }

    @Test fun `sign in, and get what the screens need`() = live {
        val p = phone("one")
        assertTrue(p.api.me().isOwner)
        assertTrue(listOf("Morning brief", "Paper watch", "Post ideas", "Server health", "Deadline nudge", "Weekly cleanup").all { t -> p.view.tasks.any { it.title == t } })
        assertEquals(setOf("trader", "paper-watcher"), p.view.agents.map { it.slug }.toSet())
        assertTrue(p.view.today.next.isNotEmpty() && p.view.today.recent.isNotEmpty() && p.view.today.runners.any { it.name == "studio" })
        assertTrue(p.agent("trader").profile.let { it.memory.isNotEmpty() && it.instructions.isNotEmpty() && it.history.isNotEmpty() })
        val first = p.api.runs(mapOf("limit" to 10))
        val second = p.api.runs(mapOf("limit" to 10, "before" to first.runs.last().id))
        assertTrue(first.hasMore && second.runs.first().id < first.runs.last().id)
        assertTrue("nothing rings on the first look", p.rang.isEmpty())
    }

    @Test fun `a wrong password says so, and a dead token is signed out`() = live {
        for ((status, call) in listOf<Pair<Int, suspend () -> Unit>>(
            401 to { Api(Demo.address, null).login(Demo.EMAIL, "not-the-password", "x") }, 401 to { Api(Demo.address, "pbs_nothing").today() },
        )) try { call(); fail() } catch (e: ApiError) { assertEquals(status, e.status); assertTrue(e.message!!.isNotEmpty()) }
    }

    @Test fun `run now, watch it live, get asked, answer, and answer again`() = live {
        val p = phone("two")
        val runner = Runner(p.api)
        val made = p.send(p.acts.runNow(p.task("Morning brief")))!!
        assertEquals("manual", made.trigger)
        assertTrue(p.view.today.running.any { it.id == made.id })

        val screen = Live({ p.book }, { p.api }) { System.currentTimeMillis() }
        screen.look(made.id, keep = true)
        val run = runner.takeRun(made.id)
        run.says("say" to "I'll read the notes.", "tool" to "Read: NOTES.md")
        screen.pull(made.id)
        assertEquals("running", screen.runs.value[made.id]!!.run.status)
        assertEquals("Read: NOTES.md", screen.runs.value[made.id]!!.events.last().text)
        run.says("tool_result" to "3 notes")
        run.ends("The draft is ready.\n\nPINGBUDDY: ask Shall I send it now, or wait until Monday?")
        screen.pull(made.id)
        val whole = screen.runs.value[made.id]!!
        assertTrue(whole.run.asks && whole.events.map { it.seq } == whole.events.map { it.seq }.distinct().sorted())
        assertEquals("opened once, readable offline", whole.events.size, Book(p.book.dir).transcript(made.id)!!.events.size)

        p.rang.clear()
        p.run()
        assertEquals(listOf(Kind.Needs to made.id), p.rang)
        p.run()
        assertEquals("rings once", 1, p.rang.size)

        val answer = p.acts.answer(made.id, "Morning brief", "Wait until Monday")
        val next = p.send(answer)!!
        assertEquals("reply" to made.id, next.trigger to next.parentRunId)
        assertTrue(p.view.today.needsYou.none { it.id == made.id })
        assertEquals("Wait until Monday", p.api.run(made.id).run.reply)

        // The answer to that send got lost: the phone sends the same row once more.
        p.book.add(answer.copy(op = "again", tried = true))
        p.run()
        assertTrue(p.no.isEmpty())
        // A second phone says something else, too late.
        p.send(p.acts.answer(made.id, "Morning brief", "Send it"))
        assertEquals(1, p.no.size)
        assertEquals("Send it", p.book.refused.value.single().row.text)
        assertEquals(1, p.api.runs(mapOf("limit" to 20)).runs.count { it.parentRunId == made.id })
        runner.takeRun(next.id).ends("Waiting.\n\nPINGBUDDY: quiet")
    }

    @Test fun `the same Run now sent twice starts one run`() = live {
        val p = phone("three")
        val task = p.task("Weekly cleanup")
        val made = p.send(p.acts.runNow(task))!!
        // As after a lost answer: the row says it went out, and knows the newest run from before.
        p.book.add(p.acts.runNow(task).copy(tried = true, marker = made.id - 1))
        p.made.clear()
        p.run()
        assertEquals("found, not started again", made.id, p.made.single()!!.id)
        assertEquals(1, p.api.runs(mapOf("task_id" to task.id)).runs.count { it.id >= made.id })
        assertNull(p.send(p.acts.stop(made.id, "x")))
        assertFalse(p.api.run(made.id).run.going)
        // Stopping it again is no error.
        p.send(p.acts.stop(made.id, "x"))
        assertTrue(p.no.isEmpty())
    }

    @Test fun `messages, one after another and one that got lost`() = live {
        val p = phone("four")
        val agent = p.agent("paper-watcher")
        val first = p.send(p.acts.message(agent, "Any news?"))!!
        val lost = Acts.mark(p.acts.message(agent, "Only from this week"), p.api.runs(mapOf("agent" to agent.id)).runs).copy(tried = true)
        p.api.send("POST", "/agents/${agent.id}/message", Acts.request(lost).body)
        p.book.add(lost)
        p.made.clear()
        p.run()
        assertEquals("the server joins them while the first waits", first.id, p.made.single()!!.id)
        val input = p.api.run(first.id).run.input
        assertEquals(input, 1, Regex("Only from this week").findAll(input).count())
        Runner(p.api).takeRun(first.id).ends("Two new ones.")
        p.rang.clear()
        p.run()
        assertEquals(listOf(Kind.Finished to first.id), p.rang.filter { it.second == first.id })
    }

    /** What the web app's chat does. The server leaves the question open; see `Overlay.movedOn`. */
    @Test fun `an agent's question that was answered by a plain message is gone here`() = live {
        val p = phone("five")
        val agent = p.agent("trader")
        val runner = Runner(p.api)
        val turn = p.send(p.acts.message(agent, "Look at the list"))!!
        runner.takeRun(turn.id).ends("Looked.\n\nPINGBUDDY: ask Shall I go on?")
        p.run()
        assertTrue(p.view.today.needsYou.any { it.id == turn.id })
        val said = p.api.send("POST", "/agents/${agent.id}/message", Acts.request(p.acts.message(agent, "Yes")).body)!!
        p.run()
        assertTrue("the server still lists it", p.api.today().needsYou.any { it.id == turn.id })
        assertTrue(p.view.today.needsYou.none { it.id == turn.id })
        runner.takeRun(said.id).ends("Done.")
    }

    @Test fun `make, change, pause, delete and restore a task`() = live {
        val p = phone("six")
        val local = LocalDateTime.of(2026, 12, 25, 12, 0)
        val form = Starter.all.first { it.title == "Server health" }.fill(Form(plan = Plan.fresh(local))).copy(title = "Disk watch", perDay = "5")
        assertNull(form.problem())
        val made = p.api.createTask(form.body())
        assertTrue(made.nextRunAt != null && made.scheduleText.isNotEmpty() && made.maxRunsPerDay == 5)
        assertEquals("what comes back is what was typed", form.copy(id = made.id), Form.of(made, local))
        val changed = p.api.updateTask(made.id, Form.of(made, local).copy(plan = Plan("weekly", days = listOf("sun"), times = listOf("11:00")), notify = "never").body())
        assertEquals("weekly" to "never", changed.schedule.kind to changed.notify)
        p.run()
        p.send(p.acts.pause(p.task("Disk watch"), true))
        assertTrue(p.task("Disk watch").paused)
        p.send(p.acts.pause(p.task("Disk watch"), false))
        assertFalse(p.task("Disk watch").paused)
        val link = p.api.eventLink(made.id, true)
        assertNotNull(p.api.tasks().first { it.id == made.id }.eventUrl.also { assertTrue("$link", it!!.startsWith("/")) })
        p.api.deleteTask(made.id)
        assertTrue(p.api.tasks(deleted = true).any { it.id == made.id })
        p.api.restoreTask(made.id)
        p.api.deleteTask(made.id)
        try { p.api.createTask(form.copy(plan = Plan("cron", cron = "nonsense")).body()); fail() } catch (e: ApiError) { assertTrue(e.message, e.status in 400..422 && e.message!!.isNotEmpty()) }
    }

    @Test fun `the next five times, and a schedule in words`() = live {
        val p = phone("seven")
        for (s in Starter.all) assertEquals(s.title, 5, p.api.preview(s.schedule).next.size)
        assertTrue(p.api.preview(Plan().schedule()).let { it.next.isEmpty() && it.text.isNotEmpty() })
        val words = p.api.parse("every weekday at 9:30")
        assertEquals(listOf("09:30"), words.schedule!!.times)
        assertEquals("weekly", words.schedule!!.kind)
        assertTrue(p.api.parse("whenever you like").let { it.schedule == null && it.text.isNotEmpty() })
    }

    @Test fun `pause all, and the stream tells everyone`() = live {
        val p = phone("eight")
        val heard = java.util.concurrent.CopyOnWriteArrayList<String>()
        var open = false
        val listening = kotlinx.coroutines.CoroutineScope(Dispatchers.IO).launch { p.api.stream({ open = true }) { heard += (it["type"] as JsonPrimitive).content } }
        withTimeout(10_000) { while (!open) delay(20) }
        p.send(p.acts.pauseAll(true))
        assertTrue(p.api.today().paused && p.view.today.paused)
        p.send(p.acts.pauseAll(false))
        assertFalse(p.api.today().paused)
        withTimeout(10_000) { while ("settings.changed" !in heard) delay(20) }
        listening.cancelAndJoin()
    }
}
