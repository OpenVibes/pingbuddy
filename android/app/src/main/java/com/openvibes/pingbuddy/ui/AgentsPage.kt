package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times

@Composable
fun AgentsPage(model: Model, c: Copy, t: Times) {
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 14.dp, end = 14.dp, bottom = 90.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item("head") {
            Column(Modifier.padding(top = 18.dp)) {
                Heading("Agents", Modifier.padding(bottom = 6.dp), Skin.text, Type.title)
                Hint("Helpers you chat with. Each keeps its own folder, memory and conversation.")
            }
        }
        if (c.agents.isEmpty()) item("none") { Hint("No agents yet. Make one in the web app and give it a role; you can chat with it here.") }
        items(c.agents, { it.id }) { AgentCard(model, t, it) }
    }
}

@Composable
private fun AgentCard(model: Model, t: Times, a: Agent) = Card(onClick = { model.open("agent:${a.id}") }) {
    Column(Modifier.padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = 10.dp)) {
        Text(a.name, style = Type.strong, color = if (a.enabled) Skin.text else Skin.muted)
        if (a.role.isNotEmpty()) Text(a.role, style = Type.small, color = Skin.muted, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 2.dp))
        Box(Modifier.padding(top = 6.dp)) { StateDot(a) }
    }
    a.lastTurn?.let { last ->
        Line()
        Row(Modifier.fillMaxWidth().clickable(onClickLabel = "Open the last turn", role = Role.Button) { model.open("run:${last.id}") }.defaultMinSize(minHeight = 48.dp).padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            val (word, tone) = Say.chip(last.status)
            Chip(word, tone)
            Text(Say.plain(last.summary).ifEmpty { "Turn #${last.number}" }, style = Type.small, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(horizontal = 8.dp))
            Hint(t.ago(last.finishedAt))
        }
    }
}

/** The colour is never alone: the word says the same. */
@Composable
fun StateDot(a: Agent) = Row(verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(8.dp).clip(CircleShape).background(when (a.status) { "idle" -> Skin.ok; "working" -> Skin.accent; "needs_you" -> Skin.warn; else -> Skin.edge }))
    Text(Say.agentStatus[a.status] ?: a.status, style = Type.label, modifier = Modifier.padding(start = 7.dp))
    if (a.statusLine.isNotEmpty()) Text(a.statusLine, style = Type.small, color = Skin.muted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 8.dp))
}
