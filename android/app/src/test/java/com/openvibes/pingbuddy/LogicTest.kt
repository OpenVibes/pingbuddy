package com.openvibes.pingbuddy

import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Event
import com.openvibes.pingbuddy.data.NextUp
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.Today
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.data.isPrivate
import com.openvibes.pingbuddy.data.tidyAddress
import com.openvibes.pingbuddy.logic.Acts
import com.openvibes.pingbuddy.logic.Kind
import com.openvibes.pingbuddy.logic.News
import com.openvibes.pingbuddy.logic.Overlay
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.logic.Told
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class LogicTest {
    private val now = Instant.parse("2026-12-25T10:00:00Z")
    private val acts = Acts(now)
    private fun run(id: Int, status: String = "done", at: String = "2026-12-25T09:50:00Z", task: Int? = 1, agent: Int? = null, trigger: String = "schedule") =
        Run(id, taskId = task, taskTitle = if (task == null) "" else "T$task", number = id, trigger = trigger, status = status, createdAt = at, finishedAt = at.takeIf { status !in Run.GOING }, agentId = agent)
    private fun copy(recent: List<Run> = emptyList(), needs: List<Run> = emptyList(), tasks: List<Task> = listOf(Task(1, "T1", notify = "result")), at: String = "2026-12-25T10:00:00Z") =
        Copy(1, Today(now = at, recent = recent, needsYou = needs), tasks)

    // ---- what counts as too late

    @Test fun `what starts an agent is asked again after ten minutes, everything else still goes`() {
        val run = acts.runNow(Task(1, "T"))
        assertFalse(run.isOld(now.plusSeconds(600)))
        assertTrue(run.isOld(now.plusSeconds(601)))
        assertTrue("a clock set back an hour can't be trusted", run.isOld(now.minusSeconds(3600)))
        assertEquals(setOf(What.Run, What.Retry, What.Continue, What.Resume, What.ResumeAll), What.entries.filter { it.starts }.toSet())
        assertFalse(acts.answer(1, "T", "Yes").isOld(now.plusSeconds(86_400)))
        assertFalse(acts.stop(1, "T").isOld(now.plusSeconds(86_400)))
    }

    @Test fun `asking again is a new wish with a new clock`() {
        val old = acts.runNow(Task(1, "T")).copy(marker = 4, tried = true)
        val again = Acts(now.plusSeconds(4000)).again(old)
        assertFalse(again.isOld(now.plusSeconds(4000)))
        assertTrue(again.op != old.op && again.marker == null && !again.tried)
    }

    // ---- a lost answer

    @Test fun `a lost Run now is found by what came after it`() {
        val row = Acts.mark(acts.runNow(Task(1, "T")), listOf(run(9), run(8)))
        assertEquals(9, row.marker)
        assertNull(Acts.arrived(row, listOf(run(10, trigger = "schedule"), run(9, trigger = "manual"))))
        assertEquals(11, Acts.arrived(row, listOf(run(12, trigger = "schedule"), run(11, trigger = "manual"), run(9)))!!.id)
    }

    @Test fun `a lost message is found, also when the server joined it to one that was waiting`() {
        val queued = run(9, "queued", task = null, agent = 2, trigger = "message").copy(input = "Hello")
        val row = Acts.mark(acts.message(Agent(2, name = "Trader"), "And this"), listOf(queued))
        assertNull(Acts.arrived(row, listOf(queued)))
        assertEquals(9, Acts.arrived(row, listOf(queued.copy(input = "Hello\n\nAnd this")))!!.id)
        assertEquals(10, Acts.arrived(row, listOf(run(10, "queued", task = null, agent = 2, trigger = "message").copy(input = "And this"), queued))!!.id)
        // The same words twice on purpose: the first one doesn't count as the second.
        val same = Acts.mark(acts.message(Agent(2, name = "Trader"), "Hello"), listOf(queued))
        assertNull(Acts.arrived(same, listOf(queued)))
    }

    @Test fun `follow-ups are found by the run they belong to`() {
        val parent = run(5)
        val row = acts.followUp(parent, "T", "More").copy(marker = 9)
        assertNull(Acts.arrived(row, listOf(run(10, trigger = "reply").copy(parentRunId = 4))))
        assertEquals(10, Acts.arrived(row, listOf(run(10, trigger = "reply").copy(parentRunId = 5)))!!.id)
        assertNull("never looked up before it was sent", Acts.arrived(row.copy(marker = null), listOf(run(10, trigger = "reply").copy(parentRunId = 5))))
    }

    @Test fun `waiting between tries doubles from 5 seconds to 15 minutes`() =
        assertEquals(listOf(5L, 10, 20, 40, 80, 160, 320, 640, 900, 900), (0..9).map { Acts.pause(it) / 1000 })

    // ---- what shows at once

    @Test fun `taps show before the server knows`() {
        val c = copy(needs = listOf(run(3, "needs_you"), run(4, "needs_you"))).let { it.copy(today = it.today.copy(next = listOf(NextUp(it.tasks[0], "2026-12-25T11:00:00Z")))) }
        val v = Overlay.apply(c, listOf(acts.answer(3, "T1", "Yes"), acts.pause(c.tasks[0], true), acts.pauseAll(true)))
        assertEquals(listOf(4), v.today.needsYou.map { it.id })
        assertTrue(v.today.paused && v.tasks[0].paused && v.today.next.isEmpty())
        assertEquals(c, Overlay.apply(c, emptyList()))
    }

    @Test fun `an agent's question goes when the chat went on, a task's question stays`() {
        val q = run(5, "needs_you", task = null, agent = 2, trigger = "message")
        assertTrue(Overlay.movedOn(q, listOf(run(6, "queued", task = null, agent = 2, trigger = "message"))))
        assertFalse("another agent", Overlay.movedOn(q, listOf(run(6, task = null, agent = 3, trigger = "message"))))
        assertFalse("its own schedule", Overlay.movedOn(q, listOf(run(6, task = 1, agent = 2))))
        assertFalse("before the question", Overlay.movedOn(q, listOf(run(4, task = null, agent = 2, trigger = "message"))))
        assertFalse(Overlay.movedOn(run(5, "needs_you"), listOf(run(6, trigger = "manual"))))
    }

    // ---- notifications

    @Test fun `the first look rings for nothing, the next one only for what is new`() {
        val (none, told) = News.since(Told(), copy(listOf(run(1)), listOf(run(2, "needs_you"))), emptyList())
        assertTrue(none.isEmpty())
        val (items, then) = News.since(told, copy(listOf(run(4, "failed", "2026-12-25T10:03:00Z"), run(1)), listOf(run(3, "needs_you", "2026-12-25T10:02:00Z"), run(2, "needs_you")), at = "2026-12-25T10:05:00Z"), emptyList())
        assertEquals(listOf(Kind.Needs to 3, Kind.Failed to 4), items.map { it.kind to it.run.id })
        assertTrue("never twice", News.since(then, copy(listOf(run(4, "failed", "2026-12-25T10:03:00Z")), listOf(run(3, "needs_you"), run(2, "needs_you")), at = "2026-12-25T10:20:00Z"), emptyList()).first.isEmpty())
    }

    @Test fun `a run that finished in the same second as the last look isn't lost or told twice`() {
        val told = Told("2026-12-25T10:00:00Z", listOf(1))
        val (items, then) = News.since(told, copy(listOf(run(2, at = "2026-12-25T10:00:00Z"), run(1, at = "2026-12-25T10:00:00Z")), at = "2026-12-25T10:00:00Z"), emptyList())
        assertEquals(listOf(2), items.map { it.run.id })
        assertTrue(News.since(then, copy(listOf(run(2, at = "2026-12-25T10:00:00Z"))), emptyList()).first.isEmpty())
    }

    @Test fun `the phone keeps to the task's own rule, as mail does`() {
        fun kind(rule: String, r: Run, fallback: String = "") = News.kind(r, Task(1, notify = rule, fallbackAgent = fallback))
        assertEquals(Kind.Finished, kind("result", run(1)))
        assertNull(kind("failure", run(1)))
        assertNull(kind("changed", run(1)))
        assertEquals(Kind.Finished, kind("changed", run(1).copy(notify = "notify")))
        assertNull(kind("result", run(1).copy(notify = "quiet")))
        for (s in listOf("failed", "timeout", "limited")) assertEquals(Kind.Failed, kind("failure", run(1, s)))
        assertNull(kind("never", run(1, "failed")))
        assertEquals("a question always rings", Kind.Needs, kind("never", run(1, "needs_you")))
        assertNull("another agent took over", kind("failure", run(1, "limited").copy(agent = "claude"), "codex"))
        assertNull(kind("result", run(1, "stopped")))
        assertEquals(Kind.Finished, News.kind(run(1, task = null, agent = 2, trigger = "message"), null))
        assertNull("it answers by mail", News.kind(run(1, task = null, agent = 2, trigger = "mail"), null))
        assertNull(News.kind(run(1, "failed", task = null, agent = 2, trigger = "undo"), null))
    }

    @Test fun `twenty new results mean there may be more`() {
        val told = Told("2026-12-25T09:00:00Z")
        val many = (1..20).map { run(it) }
        assertTrue(News.needsMore(told, copy(many)))
        assertFalse(News.needsMore(told, copy(many.drop(1) + run(1, at = "2026-12-25T08:00:00Z"))))
        assertFalse("nothing to catch up with on the first look", News.needsMore(Told(), copy(many)))
        assertFalse(News.farEnough(told, listOf(run(1, at = "2026-12-25T04:00:00Z"))))
        assertTrue(News.farEnough(told, listOf(run(1, at = "2026-12-25T02:59:00Z"))))
    }

    // ---- words

    @Test fun `times are the server's, in the web app's words`() {
        val t = Times(now, ZoneId.of("Asia/Kolkata"))
        assertEquals("15:30", t.at("2026-12-25T10:00:00Z"))
        assertEquals("Yesterday 15:30", t.at("2026-12-24T10:00:00Z"))
        assertEquals("Tomorrow 00:30", t.at("2026-12-25T19:00:00Z"))
        assertEquals("Fri 18 Dec 15:30", t.at("2026-12-18T10:00:00Z"))
        assertEquals("in 12 min · 15:42", t.next("2026-12-25T10:12:00Z"))
        assertEquals("just now", t.ago("2026-12-25T09:59:30Z"))
        assertEquals("2 h 5 min ago", t.ago("2026-12-25T07:55:00Z"))
        assertEquals("1 day ago", t.ago("2026-12-24T09:00:00Z"))
        assertEquals("", t.at(null))
        assertEquals(listOf("", "4 s", "2 min 5 s", "1 h 1 min"), listOf(null, 4.2, 125.0, 3660.0).map(Times::duration))
        assertEquals("UTC", Times.zone("Nowhere/Else").id)
    }

    @Test fun `every state and trigger of the server has a word`() {
        for (s in listOf("queued", "taken", "running", "done", "failed", "stopped", "timeout", "limited", "needs_you", "cancelled", "skipped")) assertTrue(s, s in Say.status)
        assertEquals("Answered", Say.chip(run(1, "needs_you").copy(reply = "Yes")).first)
        assertEquals("Done · quiet", Say.chip(run(1).copy(notify = "quiet")).first)
        for (w in What.entries) { val r = Row("x", w, title = "Trader"); listOf(Say.doing(r), Say.waits(r)).forEach { assertTrue(it.isNotEmpty()) } }
    }

    @Test fun `the last line is what the agent does, not what a tool printed`() {
        val events = listOf(Event(1, kind = "say", text = "## I'll **look** at `df`"), Event(2, kind = "tool", text = "Bash: df -h"), Event(3, kind = "tool_result", text = "/dev 68%"))
        assertEquals("Bash: df -h", Say.lastLine(events))
        assertEquals("I'll look at df", Say.lastLine(events.take(1)))
        assertEquals("Bash" to "df -h", Say.tool("Bash: df -h"))
        assertEquals("", Say.lastLine(emptyList()))
    }

    @Test fun `memory is a list without its headings`() = assertEquals(listOf("likes tea", "never posts", "plain"), Say.memory("# Memory\n\n- likes tea\n1. never posts\nplain\n"))

    @Test fun addresses() {
        assertEquals("http://100.64.0.1:8750", tidyAddress(" 100.64.0.1:8750/app/ "))
        assertEquals("https://my-server.example.ts.net", tidyAddress("https://my-server.example.ts.net/mcp"))
        assertNull(tidyAddress("not an address"))
        listOf("http://100.64.0.1", "http://100.127.255.1", "http://10.1.2.3", "http://172.16.0.1", "http://172.31.9.9", "http://192.168.1.4", "https://my-server.example.ts.net", "http://my-server.local", "http://localhost:8752", "http://[fd7a::1]:8750")
            .forEach { assertTrue(it, isPrivate(it)) }
        listOf("http://100.128.0.1", "http://100.63.0.1", "http://172.32.0.1", "http://192.169.0.1", "http://8.8.8.8", "http://example.com", "http://10.example.com", "http://notlocal.example").forEach { assertFalse(it, isPrivate(it)) }
    }
}
