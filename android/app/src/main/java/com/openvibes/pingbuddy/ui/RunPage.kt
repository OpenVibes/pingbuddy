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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Commit
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Event
import com.openvibes.pingbuddy.data.Row as Waiting
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runner
import com.openvibes.pingbuddy.data.Transcript
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.logic.Tone

/** A run as a conversation: what came out first, then every line of it, live while it goes on. */
@Composable
fun RunPage(model: Model, c: Copy, t: Times, id: Int) {
    val live = model.app.live
    val all by live.runs.collectAsState()
    var problem by remember { mutableStateOf<ApiError?>(null) }
    DisposableEffect(id) {
        live.look(id, keep = true)
        model.app.notifier.seen(id)
        onDispose { live.leave(id) }
    }
    LaunchedEffect(id, c.here) {
        problem = null
        try { live.pull(id) } catch (e: ApiError) { problem = e }
    }
    val whole = all[id]
    val run = whole?.run ?: c.run(id)
    if (run == null) {
        Header("Run", model::back)
        return Empty(problem?.let {
            when {
                it.status == 404 -> "This run is no longer on the server."
                it.refused -> it.message.orEmpty()
                else -> "This run wasn't opened on this phone yet, and the server can't be reached."
            }
        } ?: "One moment…")
    }
    val name = Say.title(run, c)
    val agent = c.agent(run.agentId)
    val waiting = model.book.collectAsState().value?.waiting?.collectAsState()?.value.orEmpty().filter { it.target == id && it.what in ABOUT_RUNS }
    Header("$name #${run.number}", model::back) {
        val (word, tone) = if (waiting.any { it.what == What.Answer }) "Answered" to Tone.Plain else Say.chip(run)
        Box(Modifier.padding(end = 12.dp)) { Chip(word, tone) }
    }
    val list = rememberLazyListState()
    val events = whole?.events.orEmpty()
    // Follows the end while it runs, unless somebody has scrolled up to read.
    val atEnd by remember { derivedStateOf { list.layoutInfo.let { i -> (i.visibleItemsInfo.lastOrNull()?.index ?: 0) >= i.totalItemsCount - 3 } } }
    var follow by remember { mutableStateOf(false) }
    LaunchedEffect(atEnd, list.isScrollInProgress) { if (list.isScrollInProgress) follow = atEnd }
    LaunchedEffect(events.size) { if (run.going && follow) list.animateScrollToItem((list.layoutInfo.totalItemsCount - 1).coerceAtLeast(0)) }

    LazyColumn(Modifier.fillMaxSize().imePadding(), list, contentPadding = PaddingValues(start = 14.dp, end = 14.dp, top = 10.dp, bottom = 90.dp)) {
        item("facts") {
            Hint(Say.meta(run, t) + " · " + Say.cli(run.agent, run.model))
            if (run.going && run.startedAt != null) Text("Running for ${Times.duration(t.since(run.startedAt))}", style = Type.small)
            if (problem != null && whole != null) Hint("Offline. This is from ${t.ago(java.time.Instant.ofEpochMilli(whole.here))}.", color = Skin.warn)
            waiting.forEach { Hint("${Say.waits(it)}: waiting to be sent.", color = Skin.warn) }
        }
        if (run.asks && waiting.none { it.what == What.Answer }) item("ask") { Box(Modifier.padding(top = 10.dp)) { AskCard(model, c, t, run, open = false) } }
        else if (run.question.isNotEmpty()) item("asked") {
            Section("It asked")
            Card { Column(Modifier.padding(14.dp)) { Text(run.question, style = Type.body); if (run.reply.isNotEmpty()) Text("You answered: ${run.reply}", style = Type.strong, modifier = Modifier.padding(top = 8.dp)) } }
        }
        item("actions") { Actions(model, run, name, agent) }
        if (run.error.isNotEmpty() && run.status !in Run.FAILURES) item("why") { Hint(run.error, Modifier.padding(top = 8.dp)) }
        else if (run.error.isNotEmpty()) item("error") { Box(Modifier.padding(top = 8.dp).fillMaxWidth().clip(Corner).background(Skin.badGround).border(1.dp, Skin.badEdge, Corner).padding(12.dp)) { SelectionContainer { Text(run.error, style = Type.small, color = Skin.bad) } } }
        if (run.input.isNotEmpty() && run.trigger != "undo") item("input") { Section("Message"); Card { SelectionContainer { Text(run.input, style = Type.body, modifier = Modifier.padding(14.dp)) } } }
        if (run.result.isNotEmpty()) item("result") { Section("Result"); Card { Written(run.result, Modifier.padding(14.dp)) } }
        if (run.changed.isNotEmpty() || run.diffstat.isNotEmpty()) item("files") {
            Section("Files changed")
            Mono(run.diffstat.trimEnd().ifEmpty { run.changed.joinToString("\n") })
        }
        item("log") {
            Section("Transcript") { if (run.going) Chip("live", Tone.Live) }
            when {
                events.isEmpty() && run.going -> Hint("Waiting for the agent's first words…")
                events.isEmpty() && whole == null && problem != null -> Hint("It wasn't opened on this phone yet, and the server can't be reached.")
                events.isEmpty() && whole != null -> Hint("No transcript for this run.")
            }
            if ((whole?.left ?: 0) > 0) Hint("The first ${whole!!.left} lines are left out here. The web app has them.")
        }
        items(events, { it.seq }) { Heard(it) }
        item("more") {
            Fold("Details") { Facts(run, t) }
            run.payload?.let { p -> Fold("Event that started this run") { Mono(remember(p) { PRETTY.encodeToString(kotlinx.serialization.json.JsonObject.serializer(), p) }) } }
            whole?.prompt?.takeIf { it.isNotEmpty() }?.let { p -> Fold("Prompt sent to the agent") { SelectionContainer { Text(p, style = Type.mono) } } }
        }
    }
}

private val ABOUT_RUNS = setOf(What.Answer, What.FollowUp, What.Continue, What.Retry, What.Stop)
private val PRETTY = kotlinx.serialization.json.Json { prettyPrint = true }

@Composable
private fun Actions(model: Model, run: Run, name: String, agent: Agent?) {
    var asking by remember { mutableStateOf("") }
    val acts = { model.app.acts() }
    Wrap(Modifier.padding(top = 8.dp)) {
        if (model.rights.canRun) {
            if (run.going) Btn("Stop", { model.act(acts().stop(run.id, name)) }, look = Look.Danger)
            else {
                if (run.taskId != null && run.agentId == null && run.status in setOf("done", "failed") && run.sessionId.isNotEmpty()) Btn("Reply", { asking = "reply" }, look = Look.Primary)
                if (run.canContinue) Btn("Continue", { asking = "continue" })
                Btn("Retry", { model.act(acts().retry(run, name)) })
            }
        }
        if (agent != null) Btn("Open chat", { model.open("agent:${agent.id}") }) else if (run.taskId != null) Btn("Open task", { model.open("task:${run.taskId}") }, look = Look.Quiet)
    }
    val close = { asking = "" }
    if (asking.isNotEmpty()) {
        val key = "$asking:${run.id}"
        val words = model.draft(key)
        val reply = asking == "reply"
        Sheet(if (reply) "Reply" else "Continue in tmux", close) {
            Hint(if (reply) "Starts a new run in the same agent session." else "Opens this conversation again in a tmux session on ${run.runner.ifEmpty { "the runner" }}, so you can attach there and keep going.", Modifier.padding(bottom = 10.dp))
            Field(words, { model.keepDraft(key, it) }, if (reply) "What should the agent do next?" else "What to say first (optional)", lines = 3)
            SheetEnd(if (reply) "Send" else "Continue", {
                model.act(if (reply) acts().followUp(run, name, words) else acts().proceed(run, name, words))
                model.keepDraft(key, "")
                close()
            }, "Cancel", close, enabled = !reply || words.isNotBlank())
        }
    }
}

/** One line of the transcript: what the agent said, the tools it used, and what they gave. */
@Composable
private fun Heard(e: Event) {
    val space = Modifier.padding(vertical = 4.dp)
    when (e.kind) {
        "say" -> Box(space.fillMaxWidth().clip(Corner).background(Skin.panel).border(1.dp, Skin.line, Corner)) { Written(e.text, Modifier.padding(12.dp)) }
        "tool" -> {
            val (tool, rest) = Say.tool(e.text)
            Row(space.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(tool, style = Type.label, color = Skin.accent)
                if (rest.isNotEmpty()) Text(rest, style = Type.mono, color = Skin.muted, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 8.dp))
            }
        }
        "tool_result" -> {
            var open by rememberSaveable(e.seq) { mutableStateOf(false) }
            Column(space.fillMaxWidth()) {
                Row(
                    Modifier.fillMaxWidth().clip(Corner).clickable(onClickLabel = if (open) "Hide the output" else "Show the output", role = Role.Button) { open = !open }.defaultMinSize(minHeight = 48.dp).padding(horizontal = 10.dp)
                        .semantics { stateDescription = if (open) "open" else "closed" },
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Output", style = Type.label, color = Skin.muted)
                    Text(if (open) "" else Say.firstLine(e.text).ifEmpty { "(empty)" }, style = Type.mono, color = Skin.muted, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(horizontal = 8.dp))
                    Icon(if (open) Icons.Up else Icons.Down, null, Modifier.size(18.dp), tint = Skin.muted)
                }
                if (open) Mono(e.text)
            }
        }
        "log" -> Mono(e.text, space)
        else -> Text(e.text, style = Type.mono, color = if (e.kind == "stderr") Skin.bad else Skin.muted, modifier = space)
    }
}

@Composable
private fun Fold(title: String, content: @Composable () -> Unit) {
    var open by rememberSaveable(title) { mutableStateOf(false) }
    Card(Modifier.padding(top = 12.dp)) {
        Row(
            Modifier.fillMaxWidth().clickable(role = Role.Button) { open = !open }.defaultMinSize(minHeight = 48.dp).padding(horizontal = 14.dp).semantics { stateDescription = if (open) "open" else "closed" },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(title, style = Type.strong, modifier = Modifier.weight(1f))
            Icon(if (open) Icons.Up else Icons.Down, null, Modifier.size(18.dp), tint = Skin.muted)
        }
        if (open) Box(Modifier.padding(start = 14.dp, end = 14.dp, bottom = 14.dp)) { content() }
    }
}

@Composable
private fun Facts(r: Run, t: Times) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    Fact("Trigger", Say.trigger(r) + if (r.attempt > 1) " · attempt ${r.attempt}" else "")
    Fact("Due", t.at(r.scheduledFor))
    Fact("Started", t.at(r.startedAt))
    Fact("Finished", t.at(r.finishedAt))
    Fact("Duration", Times.duration(r.durationS))
    Fact("CLI", Say.cli(r.agent, r.model))
    Fact("Mode", Form.MODES.firstOrNull { it.first == r.mode }?.second ?: r.mode)
    Fact("Runner", r.runner.ifEmpty { if (r.going) "waiting for one" else "" })
    Fact("Tokens", if (r.tokensIn == null && r.tokensOut == null) "" else "%,d in · %,d out".format(java.util.Locale.ENGLISH, r.tokensIn ?: 0, r.tokensOut ?: 0))
    Fact("Cost", r.costUsd?.let { (if (it < 1) "$%.3f" else "$%.2f").format(java.util.Locale.ENGLISH, it) }.orEmpty())
    Fact("Commit", r.commit.take(7))
    Fact("Exit code", r.exitCode?.takeIf { it != 0 }?.toString().orEmpty())
}

@Composable
fun Fact(name: String, value: String) {
    if (value.isEmpty()) return
    Row(Modifier.fillMaxWidth()) {
        Hint(name, Modifier.widthIn(min = 96.dp).padding(end = 10.dp))
        SelectionContainer { Text(value, style = Type.small) }
    }
}
