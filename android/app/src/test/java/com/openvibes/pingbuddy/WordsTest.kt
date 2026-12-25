package com.openvibes.pingbuddy

import com.openvibes.pingbuddy.data.PbJson
import com.openvibes.pingbuddy.data.Schedule
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.logic.Block
import com.openvibes.pingbuddy.logic.Choices
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Mark
import com.openvibes.pingbuddy.logic.Markdown
import com.openvibes.pingbuddy.logic.Plan
import com.openvibes.pingbuddy.logic.Starter
import java.time.LocalDateTime
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.jsonArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WordsTest {
    // ---- answers on buttons

    @Test fun `a question that offers answers gets them as buttons`() {
        assertEquals(listOf("Yes", "No"), Choices.of("The sync is ready. Shall I turn it on?"))
        assertEquals(listOf("Post it now", "Wait until Monday"), Choices.of("The draft is done. Should I post it now, or wait until Monday?"))
        assertEquals(listOf("1. Keep both", "2. Keep the new one"), Choices.of("Two files clash.\n1. Keep both\n2. Keep the new one"))
        assertEquals(listOf("Yes", "No"), Choices.of("Delete the old logs? (y/n)"))
        assertEquals(listOf("Yes", "No"), Choices.of("Shall I go on or not?"))
    }

    @Test fun `rather no button than a wrong one`() {
        for (q in listOf(
            "", "Which topic should I use?", "What time works for you?", "Is it the blue one or the red one or neither?", "Did it work? Shall I go on?",
            "Shall I use A, B, or C?", "Should I delete it, or is it still needed?", "I need a decision.", "1. First thing", "2. b\n3. c",
        )) assertEquals(q, emptyList<String>(), Choices.of(q))
    }

    @Test fun `a long answer is cut on the button only`() {
        assertEquals("Wait until Monday", Choices.label("Wait until Monday"))
        val cut = Choices.label("Rewrite the whole thread from the start again")
        assertTrue(cut, cut.length <= 26 && cut.endsWith("…"))
    }

    // ---- what agents write

    private fun text(b: Block) = (b as Block.Words).text.joinToString("") { it.text }

    @Test fun `markdown becomes blocks`() {
        val b = Markdown.blocks("# Title\n\nSome **bold** and `code`.\n\n- one\n- two\n\n```sh\nls -la\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n> said\n\n---\n")
        assertEquals(listOf("Title", "Words", "Points", "Code", "Table", "Quote", "Rule"), b.map { it::class.simpleName })
        assertEquals("Some bold and code.", text(b[1]))
        assertEquals(listOf(Mark.None, Mark.Strong, Mark.None, Mark.Code, Mark.None), (b[1] as Block.Words).text.map { it.mark })
        assertEquals("ls -la", (b[3] as Block.Code).text)
        assertEquals(1, (b[4] as Block.Table).rows.size)
    }

    @Test fun `only web links can be tapped`() {
        fun link(s: String) = Markdown.inline(s).firstOrNull { it.link != null }?.link
        assertEquals("https://example.com/a", link("see [this](https://example.com/a)"))
        assertNull(link("[x](javascript:alert(1))"))
        assertNull(link("[x](intent://evil)"))
        assertNull(link("[x](file:///data)"))
    }

    @Test fun `broken markdown loses no words`() {
        for (s in listOf("**half", "`half", "[a](b", "```\nnever closed", "* ", "| a |", "1.", "_a_b_", "#nospace", "> ")) {
            val all = textOf(Markdown.blocks(s))
            for (w in Regex("[a-z]{2,}").findAll(s)) assertTrue("$s -> $all", w.value in all)
        }
    }

    private fun textOf(blocks: List<Block>): String = blocks.joinToString(" ") { b ->
        when (b) {
            is Block.Words -> b.text.joinToString("") { it.text }
            is Block.Title -> b.text.joinToString("") { it.text }
            is Block.Code -> b.text
            is Block.Points -> b.items.joinToString(" ") { i -> i.joinToString("") { it.text } }
            is Block.Quote -> textOf(b.blocks)
            is Block.Table -> (listOf(b.head) + b.rows).flatten().joinToString(" ") { c -> c.joinToString("") { it.text } }
            Block.Rule -> ""
        }
    }

    // ---- the form

    private val noon = LocalDateTime.of(2026, 12, 25, 12, 20)

    @Test fun `every kind of schedule goes there and back`() {
        val all = listOf(
            Schedule("manual"), Schedule("once", at = "2026-12-26 09:30"), Schedule("every", minutes = 45), Schedule("every", minutes = 120, window = listOf("22:00", "06:00")), Schedule("every", minutes = 2880),
            Schedule("daily", times = listOf("08:30", "17:00")), Schedule("weekly", times = listOf("11:00"), days = listOf("sun")), Schedule("monthly", times = listOf("09:00"), day = 31), Schedule("cron", cron = "0 9 * * 1-5"),
        )
        for (s in all) assertEquals(s, Plan.fresh(noon).with(s).schedule())
        for ((kind, _) in Plan.KINDS) assertTrue(kind, "\"kind\":\"$kind\"" in PbJson.encodeToString(Schedule.serializer(), Plan(kind, date = "2026-12-26", time = "09:00").schedule()))
        assertEquals("days in the week's order", listOf("mon", "sun"), Plan("weekly", days = listOf("sun", "mon")).schedule().days)
    }

    @Test fun `a task goes there and back, with every field`() {
        val t = Task(
            7, "Brief", "Do it", "codex", "gpt", "high", "claude", "brief", "studio", "visible", "", Schedule("daily", times = listOf("08:30")), enabled = false, tools = listOf("smartmail", "github"),
            timeLimitMin = 45, overlap = "queue", missed = "skip", retries = 2, retryDelayMin = 15, maxRunsPerDay = 3, notify = "changed", mailPriority = "high", agentId = 2,
        )
        val body = Form.of(t, noon).body()
        val back = PbJson.decodeFromJsonElement(Task.serializer(), kotlinx.serialization.json.JsonObject(body + ("id" to kotlinx.serialization.json.JsonPrimitive(7))))
        assertEquals(t, back)
        assertEquals(22, body.size)
        assertEquals(JsonNull, Form.of(t.copy(tools = null, agentId = null), noon).body()["tools"])
        assertEquals(2, body["tools"]!!.jsonArray.size)
    }

    @Test fun `what is missing is said before it is sent`() {
        val f = Form(title = "T", prompt = "P")
        assertNull(f.problem())
        assertEquals("Give the task a title.", f.copy(title = " ").problem())
        assertEquals("Give the task a prompt.", f.copy(prompt = "").problem())
        assertEquals("Time limit must be from 1 to 240.", f.copy(timeLimit = "0").problem())
        assertEquals("Retries must be a whole number.", f.copy(retries = "x").problem())
        assertEquals("Pick at least one day.", f.copy(plan = Plan("weekly", days = emptyList())).problem())
        assertEquals("Pick the session to type into.", f.copy(mode = "ping").problem())
    }

    @Test fun `a second Save after a lost answer finds the task that was made`() {
        val f = Form(title = " My  brief ", prompt = "P")
        val made = Task(8, "My brief", "P")
        assertNull("not pressed yet", Form.savedAlready(f, listOf(made)))
        assertEquals(made, Form.savedAlready(f.copy(marker = 7), listOf(made)))
        assertNull("an older one of the same name", Form.savedAlready(f.copy(marker = 8), listOf(made)))
        assertTrue(f.copy(marker = 7).same(f))
    }

    @Test fun `the six starting points only fill the form`() {
        assertEquals(6, Starter.all.size)
        for (s in Starter.all) {
            val f = s.fill(Form(agentId = 2, plan = Plan.fresh(noon)))
            assertNull(s.title, f.problem())
            assertEquals(0, f.id)
            assertEquals(2, f.agentId)
            assertEquals(s.schedule, f.plan.schedule())
        }
    }
}
