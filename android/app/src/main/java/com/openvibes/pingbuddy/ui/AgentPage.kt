package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Commit
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Row as Waiting
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runner
import com.openvibes.pingbuddy.data.Runs
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times
import kotlinx.coroutines.launch

@Composable
fun AgentPage(model: Model, c: Copy, t: Times, id: Int) {
    val a = c.agent(id)
    if (a == null) {
        Header("Agent", model::back)
        return Empty(if (c.isEmpty) "One moment…" else "This agent is no longer on the server.")
    }
    var tab by rememberSaveable { mutableStateOf("chat") }
    Header(a.name, model::back)
    Column(Modifier.padding(horizontal = 14.dp).padding(top = 10.dp, bottom = 8.dp)) {
        StateDot(a)
        Box(Modifier.padding(top = 8.dp)) { Segmented(listOf("chat" to "Chat", "profile" to "Profile"), tab, { tab = it }) }
    }
    Line()
    if (tab == "chat") Chat(model, c, t, a) else ProfileOf(model, c, t, a)
}

@Composable
private fun Chat(model: Model, c: Copy, t: Times, a: Agent) {
    val list = remember(a.id) { RunList(model, "agent-${a.id}", mapOf("agent" to a.id), 30) }
    LaunchedEffect(list, c.here) { list.load() }
    val scope = rememberCoroutineScope()
    val runs = list.runs
    val waiting = model.book.collectAsState().value?.waiting?.collectAsState()?.value.orEmpty().filter { it.what == What.Message && it.target == a.id }
    Column(Modifier.fillMaxSize().imePadding()) {
        // Newest at the bottom, where the field is.
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), reverseLayout = true, contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp)) {
            items(waiting.reversed(), { it.op }) { w -> Mine(w.text); Hint("Waiting to be sent", Modifier.padding(bottom = 14.dp)) }
            if (runs == null) item("wait") { Hint(if (list.away) "This chat needs the server, and it can't be reached." else "One moment…") }
            else if (runs.isEmpty() && waiting.isEmpty()) item("none") { Hint("No turns yet. Say hello.") }
            itemsIndexed(runs.orEmpty(), { _, r -> r.id }) { i, r ->
                val before = runs.orEmpty().drop(i + 1).firstOrNull { it.trigger in SPOKEN && it.sessionId.isNotEmpty() }
                Column {
                    if (r.trigger in SPOKEN && r.sessionId.isNotEmpty() && before != null && before.sessionId != r.sessionId) Note("New conversation")
                    Turn(model, c, t, a, r)
                }
            }
            if (list.more) item("more") { Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) { Btn("Earlier turns", { scope.launch { list.older() } }, look = Look.Quiet) } }
        }
        if (model.rights.canRun) {
            Line()
            Column(Modifier.padding(horizontal = 14.dp).navigationBarsPadding()) {
                if (!a.enabled) Hint("This agent is turned off, so it takes no messages.", Modifier.padding(vertical = 14.dp))
                else Words(model, "agent:${a.id}", "Message ${a.name}", "Send") { model.message(a, it) }
            }
        }
    }
}

private val SPOKEN = setOf("message", "press", "setup", "mail", "continue", "reply")

@Composable
private fun Turn(model: Model, c: Copy, t: Times, a: Agent, r: Run) = Column(Modifier.fillMaxWidth().padding(bottom = 14.dp)) {
    when {
        r.trigger == "undo" -> Note("Undo of ${r.input.take(7)}")
        r.input.isNotEmpty() -> Mine(r.input)
        r.trigger == "setup" -> Note("Setup: writing its instructions from the role")
        r.taskId != null -> Note("Task: ${r.taskTitle} · ${Say.trigger(r)}")
        else -> Note(Say.trigger(r))
    }
    when {
        r.asks && c.today.needsYou.any { it.id == r.id } -> { if (r.result.isNotEmpty()) Theirs { Written(r.result) }; AskCard(model, c, t, r, open = false) }
        r.going -> Theirs(Skin.liveEdge) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                val (word, tone) = Say.chip(r)
                Chip(word, tone)
                Text(a.statusLine.ifEmpty { "Working…" }, style = Type.small, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(horizontal = 8.dp))
                if (model.rights.canRun) Btn("Stop", { model.act(model.app.acts().stop(r.id, a.name)) })
            }
        }
        r.trigger == "undo" -> Note(if (r.status == "done") r.result.ifEmpty { "Undone." } else Say.firstLine(r.error).ifEmpty { "Couldn't undo it." })
        r.status == "skipped" -> Note("Skipped" + if (r.error.isEmpty()) "." else ": ${r.error}")
        r.status in Run.FAILURES || r.status == "stopped" || r.status == "cancelled" ->
            Theirs(Skin.badEdge) { Text((if (r.status == "failed") "Couldn't finish: " else "") + Say.firstLine(r.error).ifEmpty { Say.chip(r).first + "." }, style = Type.body, color = Skin.bad) }
        else -> Theirs {
            if (r.result.isNotEmpty()) Written(r.result) else Hint("No answer.")
            if (r.question.isNotEmpty()) Text(r.question, style = Type.strong, modifier = Modifier.padding(top = 8.dp))
        }
    }
    if (r.trigger != "undo") listOf("AGENT.md" to "Instructions updated", "MEMORY.md" to "Memory updated").filter { it.first in r.changed }.forEach { (_, words) ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Hint(words + if (r.commit.isEmpty()) "" else " · ${r.commit.take(7)}", Modifier.weight(1f))
            if (model.rights.canRun && r.commit.isNotEmpty()) Btn("Undo", { model.act(model.app.acts().undoChange(a, r.commit)) }, look = Look.Quiet)
        }
    }
    Row(Modifier.clip(Corner).clickable(role = Role.Button, onClickLabel = "Open this turn") { model.open("run:${r.id}") }.defaultMinSize(minHeight = 48.dp).padding(end = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text("Turn #${r.number}", style = Type.small, color = Skin.accent)
        Hint(listOf("", t.at(r.finishedAt ?: r.startedAt ?: r.createdAt), Times.duration(r.durationS)).filterIndexed { i, s -> i == 0 || s.isNotEmpty() }.joinToString(" · "))
    }
}

@Composable
private fun Mine(text: String) = Row(Modifier.fillMaxWidth().padding(bottom = 8.dp), horizontalArrangement = Arrangement.End) {
    Box(Modifier.padding(start = 40.dp).clip(RoundedCornerShape(10.dp)).background(Skin.liveGround).border(1.dp, Skin.liveEdge, RoundedCornerShape(10.dp)).padding(horizontal = 12.dp, vertical = 9.dp)) {
        SelectionContainer { Text(text, style = Type.body) }
    }
}

@Composable
private fun Theirs(edge: Color = Skin.line, content: @Composable () -> Unit) = Column(
    Modifier.padding(end = 20.dp, bottom = 4.dp).clip(RoundedCornerShape(10.dp)).background(Skin.panel).border(1.dp, edge, RoundedCornerShape(10.dp)).padding(horizontal = 12.dp, vertical = 10.dp),
) { content() }

@Composable
private fun Note(text: String) = Hint(text, Modifier.padding(vertical = 6.dp))

@Composable
private fun ProfileOf(model: Model, c: Copy, t: Times, a: Agent) {
    val p = a.profile
    var undoing by remember { mutableStateOf<Commit?>(null) }
    var fresh by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 14.dp).navigationBarsPadding().padding(bottom = 80.dp)) {
        if (a.role.isNotEmpty()) Text(a.role, style = Type.body, modifier = Modifier.padding(top = 14.dp))
        Section("Memory")
        val memory = Say.memory(p.memory)
        if (memory.isEmpty()) Hint("Nothing remembered yet.") else Rows(memory) { Text(it, style = Type.body, modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) }
        Section("History")
        if (p.history.isEmpty()) Hint("No changes yet. Each turn that changes a file is one entry.")
        else Rows(p.history) { h ->
            Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(h.subject.ifEmpty { h.commit.take(7) }, style = Type.body)
                    Hint(listOf(t.ago(h.at), h.files.joinToString(", ")).filter { it.isNotEmpty() }.joinToString(" · "))
                }
                if (model.rights.canRun) Btn("Undo", { undoing = h }, look = Look.Quiet)
            }
        }
        Section("Scheduled tasks")
        val tasks = c.tasks.filter { it.agentId == a.id }
        if (tasks.isEmpty()) Hint("None. Tasks that belong to it run in its folder, in a fresh conversation.")
        else Rows(tasks) { task ->
            Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { model.open("task:${task.id}") }.padding(horizontal = 14.dp, vertical = 11.dp)) {
                Text(task.title, style = Type.strong)
                Hint(task.scheduleText, color = Skin.text)
                Hint(Say.next(task, t))
            }
        }
        if (model.rights.canRun) Btn("New task for ${a.name}", { model.newTaskFor(a) }, Modifier.padding(top = 8.dp), icon = Icons.Add)
        Section("Instructions")
        Card { if (p.instructions.isEmpty()) Hint("Written by the setup turn.", Modifier.padding(14.dp)) else Written(p.instructions, Modifier.padding(14.dp)) }
        if (p.skills.isNotEmpty() || a.skills.isNotEmpty()) {
            Section("Skills")
            Wrap { p.skills.ifEmpty { a.skills }.forEach { Chip(it) } }
        }
        Section("Runs on")
        Card {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Fact("CLI", Say.cli(a.agent, a.model))
                Fact("Effort", a.effort)
                Fact("Folder", a.folder)
                Fact("Runner", a.runner)
                Fact("Time limit", "${a.timeLimitMin} min")
                Fact("Turns a day", if (a.maxTurnsPerDay > 0) "${a.maxTurnsPerDay}" else "no cap")
                Fact("Mailbox", a.mailbox.address)
                Fact("Pingset", a.pingset.error.ifEmpty { if (a.pingset.linked) "linked" else "" })
                Fact("Conversation", if (a.sessionId.isNotEmpty()) "going" else "the next message starts a new one")
            }
        }
        if (model.rights.canRun && a.sessionId.isNotEmpty()) Btn("New conversation", { fresh = true }, Modifier.padding(top = 10.dp))
        Hint("Its name, role and settings are changed in the web app.", Modifier.padding(top = 10.dp))
    }
    undoing?.let { h ->
        Sheet("Undo this change?", { undoing = null }) {
            Text(h.subject, style = Type.body)
            Hint("The runner puts ${h.files.joinToString(", ").ifEmpty { "its files" }} back as before. It waits in the agent's queue like a turn.", Modifier.padding(top = 6.dp))
            SheetEnd("Undo it", { undoing = null; model.act(model.app.acts().undoChange(a, h.commit)) }, "Cancel", { undoing = null })
        }
    }
    if (fresh) Sheet("Start a new conversation?", { fresh = false }) {
        Hint("${a.name} keeps its instructions and memory, but the next message starts a fresh conversation.")
        SheetEnd("New conversation", { fresh = false; model.direct("The next message starts a new conversation.") { it.newConversation(a.id) } }, "Cancel", { fresh = false })
    }
}
