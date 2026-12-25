package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Row as Waiting
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runner
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times

@Composable
fun TodayPage(model: Model, c: Copy, t: Times) {
    val book = model.book.collectAsState().value ?: return
    val waiting by book.waiting.collectAsState()
    val old by book.old.collectAsState()
    val refused by book.refused.collectAsState()
    if (c.isEmpty) return Empty(if (model.app.reachable.collectAsState().value) "One moment…" else "Nothing here yet. It fills when the server can be reached.")
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 14.dp, end = 14.dp, bottom = 90.dp)) {
        item("head") {
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Heading("Today", style = Type.title, color = Skin.text)
                    Hint(t.day(t.now))
                }
                Btn("New task", { model.open("task:new") }, look = Look.Primary)
            }
        }
        items(old, { "old-${it.op}" }) { StillWanted(model, it, t) }
        if (waiting.isNotEmpty() || refused.isNotEmpty()) item("waits") { NotSent(model, waiting.size, refused.size) }
        if (c.today.paused) item("paused") { Paused(model) }

        if (c.today.needsYou.isNotEmpty()) {
            item("needs") { Section("Needs you", "${c.today.needsYou.size}") }
            items(c.today.needsYou, { "ask-${it.id}" }) { Box(Modifier.padding(bottom = 10.dp).animateItem()) { AskCard(model, c, t, it) } }
        }

        item("running") {
            Section("Running now", if (c.today.active == 0) "" else "${c.today.active}") {
                if (model.isOwner && !c.today.paused) Btn("Pause all", { model.act(model.app.acts().pauseAll(true)) }, look = Look.Quiet, icon = Icons.Pause)
            }
            if (c.today.running.isEmpty()) Hint("Nothing is running." + if (Say.runners(c) == 0) " No runner is online." else "", Modifier.padding(bottom = 6.dp))
        }
        items(c.today.running, { "run-${it.id}" }) { Box(Modifier.padding(bottom = 10.dp).animateItem()) { RunningCard(model, c, t, it) } }

        item("next") {
            Section("Next runs")
            if (c.today.next.isEmpty()) Hint(if (c.today.paused) "Paused: nothing is scheduled." else "No task has a schedule yet.")
            else Rows(c.today.next.take(5)) { n ->
                Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { model.open("task:${n.task.id}") }.padding(horizontal = 14.dp, vertical = 11.dp)) {
                    Text(n.task.title, style = Type.strong, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Hint(t.next(n.at), color = Skin.text)
                    Hint(n.task.scheduleText)
                }
            }
        }

        item("recent") {
            val done = c.today.recent.filterNot { it.asks }
            Section("Recent results") { Btn("All runs", { model.tab = Tab.Runs }, look = Look.Quiet) }
            if (done.isEmpty()) Hint("No finished runs yet.") else Rows(done.take(8)) { RunLine(model, c, t, it) }
        }

        item("runners") {
            Section("Runners", "${Say.runners(c)} online")
            if (c.today.runners.isEmpty()) Hint("No runner has checked in yet. A runner starts the agents on your computer; set it up in the web app.")
            else Rows(c.today.runners) { RunnerLine(it, t) }
        }
    }
}

@Composable
fun Empty(text: String) = Box(Modifier.fillMaxSize().padding(28.dp), contentAlignment = Alignment.Center) { Hint(text) }

@Composable
private fun Paused(model: Model) = Card(Modifier.padding(top = 10.dp), Skin.warnEdge) {
    Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
        Text("All runs are paused.", style = Type.strong)
        Hint("Nothing new starts until you resume; running ones go on.")
        if (model.isOwner) Btn("Resume", { model.act(model.app.acts().pauseAll(false)) }, Modifier.padding(top = 6.dp), Look.Primary)
    }
}

/** Asked for more than ten minutes ago, without a connection. It only starts if it is still wanted. */
@Composable
fun StillWanted(model: Model, r: Waiting, t: Times) = Card(Modifier.padding(top = 10.dp), Skin.warnEdge) {
    Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
        Text(Say.stillWanted(r), style = Type.strong)
        Hint("You asked ${t.ago(r.at)}, and it couldn't be sent then.")
        Wrap(Modifier.padding(top = 6.dp)) {
            Btn(Say.go(r), { model.settle(r.op, true) }, look = Look.Primary)
            Btn("No", { model.settle(r.op, false) })
        }
    }
}

@Composable
private fun NotSent(model: Model, waiting: Int, refused: Int) {
    val text = listOfNotNull(
        "$waiting waiting to be sent".takeIf { waiting > 0 }, "$refused refused by the server".takeIf { refused > 0 },
    ).joinToString(" · ")
    Card(Modifier.padding(top = 10.dp), if (refused > 0) Skin.badEdge else Skin.line, { model.open("waiting") }) {
        Row(Modifier.defaultMinSize(minHeight = 48.dp).padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(text, style = Type.small, color = if (refused > 0) Skin.bad else Skin.text, modifier = Modifier.weight(1f))
            Icon(Icons.Right, null, Modifier.size(18.dp), tint = Skin.muted)
        }
    }
}

/** What runs, with the last thing the agent did, live, and Stop. */
@Composable
private fun RunningCard(model: Model, c: Copy, t: Times, r: Run) {
    val all by model.app.live.runs.collectAsState()
    DisposableEffect(r.id) {
        model.app.live.look(r.id, keep = false)
        onDispose { model.app.live.leave(r.id) }
    }
    LaunchedEffect(r.id, c.here) { PingBuddyApp.runCatchingApi { model.app.live.pull(r.id) } }
    val line = all[r.id]?.let { Say.lastLine(it.events) }.orEmpty().ifEmpty { c.agent(r.agentId)?.statusLine.orEmpty() }
    val name = Say.title(r, c)
    val (word, tone) = Say.chip(r)
    Card(line = Skin.liveEdge, onClick = { model.open("run:${r.id}") }) {
        Column(Modifier.padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = 6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(name, style = Type.strong, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
                Text(" #${r.number}", style = Type.small, color = Skin.muted)
                Spacer(Modifier.weight(0.01f).widthIn(min = 8.dp))
                Chip(word, tone)
            }
            Hint(listOf(Say.cli(r.agent, r.model), r.runner, r.startedAt?.let { "started ${t.ago(it)}" } ?: Say.trigger(r)).filter { it.isNotEmpty() }.joinToString(" · "))
            Text(
                line.ifEmpty { if (r.status == "queued") "Waiting for a runner…" else "Waiting for output…" }, style = Type.mono, color = if (line.isEmpty()) Skin.muted else Skin.text, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(top = 8.dp).fillMaxWidth().clip(Corner).background(Skin.ground).border(1.dp, Skin.line, Corner).padding(10.dp).semantics { contentDescription = "Last line: $line" },
            )
            Row(Modifier.fillMaxWidth().padding(top = 4.dp), horizontalArrangement = Arrangement.End) { Btn("Stop", { model.act(model.app.acts().stop(r.id, name)) }) }
        }
    }
}

@Composable
private fun RunnerLine(r: Runner, t: Times) = Row(Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 11.dp), verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(8.dp).clip(CircleShape).background(if (r.online) Skin.ok else Skin.edge))
    Column(Modifier.padding(start = 10.dp)) {
        Text(r.name, style = Type.strong, color = if (r.online) Skin.text else Skin.muted)
        Hint(if (r.online) "${r.busy}/${r.slots} busy · ${r.agents.joinToString(", ").ifEmpty { "no agents" }}" else "offline · seen ${t.ago(r.lastSeen)}")
    }
}
