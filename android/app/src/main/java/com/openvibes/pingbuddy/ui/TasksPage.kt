package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Refused
import com.openvibes.pingbuddy.data.Row as Waiting
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times

@Composable
fun TasksPage(model: Model, c: Copy, t: Times) {
    var words by rememberSaveable { mutableStateOf("") }
    val find = words.trim().lowercase()
    val shown = c.tasks.filter { find.isEmpty() || find in (it.title + "\n" + it.prompt).lowercase() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 14.dp, end = 14.dp, bottom = 90.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item("head") {
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Heading("Tasks", Modifier.weight(1f), Skin.text, Type.title)
                if (model.rights.canRun) Btn("New task", { model.open("task:new") }, look = Look.Primary)
            }
        }
        if (c.tasks.size > 3) item("search") { Field(words, { words = it }, "Search tasks", hint = "Search tasks", showLabel = false, action = ImeAction.Search, leading = Icons.Search) }
        if (shown.isEmpty()) item("none") { Hint(if (c.tasks.isEmpty()) "No tasks yet. Make one and give it a schedule." else "No task matches “$words”.", Modifier.padding(top = 10.dp)) }
        items(shown, { it.id }) { TaskCard(model, c, t, it) }
    }
}

@Composable
private fun TaskCard(model: Model, c: Copy, t: Times, task: Task) {
    val off = task.paused || !task.enabled
    val owner = c.agent(task.agentId)
    Card {
        Column(Modifier.fillMaxWidth().clickable(onClickLabel = "Edit", role = Role.Button) { model.open("task:${task.id}") }.padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = 10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(task.title, style = Type.strong, color = if (off) Skin.muted else Skin.text, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
                if (off) Chip(if (task.paused) "Paused" else "Off")
            }
            Text(task.scheduleText, style = Type.body, color = if (off) Skin.muted else Skin.text)
            Hint(if (owner != null) "Agent ${owner.name}" else Say.cli(task.agent, task.model) + if (task.runner != "any") " · on ${task.runner}" else "")
        }
        Line()
        val last = task.lastRun
        if (last == null) Hint("No runs yet.", Modifier.padding(horizontal = 14.dp, vertical = 12.dp))
        else Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open the last run", role = Role.Button) { model.open("run:${last.id}") }.defaultMinSize(minHeight = 48.dp).padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            val (word, tone) = Say.chip(last.status)
            Chip(word, tone)
            Text(Say.plain(last.summary).ifEmpty { "Run #${last.number}" }, style = Type.small, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(horizontal = 8.dp))
            Hint(t.ago(last.finishedAt))
        }
        Line()
        Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 8.dp, top = 2.dp, bottom = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Hint(Say.next(task, t), Modifier.weight(1f).padding(end = 4.dp, top = if (model.rights.canRun) 0.dp else 8.dp, bottom = if (model.rights.canRun) 0.dp else 8.dp))
            if (model.rights.canRun) {
                Btn(if (task.paused) "Resume" else "Pause", { model.act(model.app.acts().pause(task, !task.paused)) }, look = Look.Quiet)
                Btn("Run now", { model.runNow(task) })
            }
        }
    }
}

@Composable
fun TrashPage(model: Model, t: Times) {
    var gone by remember { mutableStateOf<List<Task>?>(null) }
    var away by remember { mutableStateOf(false) }
    var refused by remember { mutableStateOf("") }
    var again by remember { mutableIntStateOf(0) }
    LaunchedEffect(again) {
        try {
            gone = model.app.api()?.tasks(deleted = true).orEmpty()
            away = false
            refused = ""
        } catch (e: ApiError) {
            if (e.refused) refused = e.message.orEmpty() else away = true
        }
    }
    Header("Trash", model::back)
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp).navigationBarsPadding()) {
        Hint("Deleted tasks stay here for 30 days, then they're gone with their runs.", Modifier.padding(bottom = 12.dp))
        val list = gone
        when {
            refused.isNotEmpty() -> Hint(refused, color = Skin.bad)
            away -> Hint("The trash is on the server, and it can't be reached.", color = Skin.bad)
            list == null -> Hint("One moment…")
            list.isEmpty() -> Hint("The trash is empty.")
            else -> Rows(list) { task ->
                Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 8.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(task.title, style = Type.strong)
                        Hint("${task.scheduleText} · deleted ${t.ago(task.deletedAt)}")
                    }
                    if (model.rights.canRun) Btn("Restore", { model.direct("Restored “${task.title}”.") { it.restoreTask(task.id); again++ } })
                }
            }
        }
    }
}

/** What didn't go out: still waiting, waiting for a yes, or refused. */
@Composable
fun WaitingPage(model: Model, t: Times) {
    val book = model.book.collectAsState().value ?: return
    val waiting by book.waiting.collectAsState()
    val old by book.old.collectAsState()
    val refused by book.refused.collectAsState()
    Header("Not sent", model::back)
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 14.dp).navigationBarsPadding().padding(bottom = 80.dp)) {
        if (waiting.isEmpty() && old.isEmpty() && refused.isEmpty()) Hint("Everything has been sent.", Modifier.padding(top = 16.dp))
        old.forEach { StillWanted(model, it, t) }
        if (waiting.isNotEmpty()) {
            Section("Waiting for the server") { Btn("Try now", { model.checkNow() }, look = Look.Quiet) }
            Rows(waiting) { r -> OneRow(r, "since ${t.at(r.at)}" + if (r.what.starts) " · asks again after 10 minutes" else "") { if (!r.tried) Btn("Take back", { model.takeBack(r) }) } }
        }
        if (refused.isNotEmpty()) {
            Section("Refused by the server")
            Rows(refused) { (r, why) ->
                OneRow(r, why, bad = true) {
                    Btn("Drop it", { model.settle(r.op, false) }, look = Look.Quiet)
                    Btn("Try again", { model.settle(r.op, true) })
                }
            }
        }
    }
}

@Composable
private fun OneRow(r: Waiting, about: String, bad: Boolean = false, buttons: @Composable () -> Unit) = Column(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 10.dp)) {
    Text(Say.waits(r), style = Type.strong)
    if (r.text.isNotEmpty()) SelectionContainer { Text(r.text, style = Type.body, maxLines = 8, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(vertical = 2.dp)) }
    Hint(about, color = if (bad) Skin.bad else Skin.muted)
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) { buttons() }
}
