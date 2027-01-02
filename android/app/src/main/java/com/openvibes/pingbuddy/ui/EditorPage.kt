package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Event
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runner
import com.openvibes.pingbuddy.data.Runs
import com.openvibes.pingbuddy.data.Schedule
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Starter
import com.openvibes.pingbuddy.logic.Times

/** A task with everything it has. New ones may begin from a common task; that only fills the form. */
@Composable
fun EditorPage(model: Model, c: Copy, t: Times, id: Int) {
    val task = c.task(id)
    // What the server has now, unless something here is being changed.
    LaunchedEffect(id, task) { if ((id == 0 || task != null) && (model.form.id != id || !model.unsaved)) model.begin(id) }
    val f = model.form
    var removing by remember { mutableStateOf(false) }
    Header(if (id == 0) "New task" else task?.title ?: "Task", model::back) {
        if (task != null && model.rights.canRun) IconBtn(Icons.Bin, "Delete this task", { removing = true })
    }
    if (id != 0 && task == null) return Empty(if (c.isEmpty) "One moment…" else "This task is no longer on the server.")
    if (f.id != id) return
    Column(Modifier.fillMaxSize().imePadding()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 14.dp).padding(bottom = 24.dp)) {
            if (task != null) Last(model, t, task)
            else if (f.title.isBlank() && f.prompt.isBlank()) Starters(model, f)
            Section("Task")
            Field(f.title, { model.edit(f.copy(title = it)) }, "Title", hint = "Morning brief", action = ImeAction.Next)
            Field(f.prompt, { model.edit(f.copy(prompt = it)) }, "Prompt", Modifier.padding(top = 12.dp), hint = "What should the agent do each run? Say what to look at, what to produce, and when to ask you.", lines = 5)
            Hint("The run's header, NOTES.md and the PINGBUDDY: line are added for you.", Modifier.padding(top = 5.dp))
            Section("Schedule")
            ScheduleEditor(model, f, t)
            Section("Who runs it")
            Who(model, c, f)
            if (f.agentId == null) { Section("Where"); Where(model, c, f); Section("Tools"); Tools(model, f) }
            Section("Rules")
            Rules(model, f)
            if (task != null) { Section("Event link"); EventLink(model, task) }
        }
        if (model.rights.canRun) {
            Line()
            Column(Modifier.background(Skin.panel).navigationBarsPadding().padding(horizontal = 14.dp, vertical = 6.dp)) {
                if (model.unsaved) Row(verticalAlignment = Alignment.CenterVertically) {
                    Hint(if (id == 0) "Not saved yet, kept on this phone" else "Unsaved changes, kept on this phone", Modifier.weight(1f))
                    Btn("Discard", model::throwAway, look = Look.Quiet)
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    val plain = id != 0 && !model.unsaved
                    Btn(if (id == 0) "Save and run" else if (plain) "Run now" else "Save and run", { if (plain) model.runNow(task!!) else model.save(run = true) }, Modifier.weight(1f), enabled = !model.saving)
                    Btn(if (model.saving) "Saving…" else "Save", { model.save() }, Modifier.weight(1f), Look.Primary, enabled = !model.saving && !plain)
                }
            }
        }
    }
    if (removing && task != null) Sheet("Delete “${task.title}”?", { removing = false }) {
        Hint("It goes to the trash for 30 days, with its runs. You can restore it.")
        SheetEnd("Delete", { removing = false; model.delete(task) }, "Keep it", { removing = false })
    }
}

@Composable
private fun Last(model: Model, t: Times, task: Task) = Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
    Column(Modifier.weight(1f)) {
        Text(if (task.paused) "Paused" else Say.next(task, t), style = Type.small)
        Hint(Model.count(task.runCount, "run"))
    }
    task.lastRun?.let { last -> Btn("Last run", { model.open("run:${last.id}") }, look = Look.Quiet) }
    if (model.rights.canRun) Btn(if (task.paused) "Resume" else "Pause", { model.act(model.app.acts().pause(task, !task.paused)) })
}

@Composable
private fun Starters(model: Model, f: Form) {
    Section("Start from a common task")
    Rows(Starter.all) { s ->
        Row(Modifier.fillMaxWidth().clickable(role = Role.Button) { model.edit(s.fill(f)) }.defaultMinSize(minHeight = 54.dp).padding(horizontal = 14.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(s.title, style = Type.strong)
                Hint(s.about)
            }
            Icon(Icons.Add, null, Modifier.size(18.dp), tint = Skin.muted)
        }
    }
    Hint("It only fills the form. Nothing is saved until you press Save.", Modifier.padding(top = 6.dp))
}

@Composable
private fun Who(model: Model, c: Copy, f: Form) {
    if (c.agents.isNotEmpty()) {
        Label("Belongs to agent", first = true)
        Pills(listOf<Pair<Int?, String>>(null to "None") + c.agents.map { it.id to it.name }, f.agentId) { model.edit(f.copy(agentId = it)) }
    }
    val owner = c.agent(f.agentId)
    if (f.agentId != null) Hint("Runs as ${owner?.name ?: "that agent"}: its own CLI, model, effort, folder, runner and tools are used, in a fresh conversation.", Modifier.padding(top = 8.dp))
    else {
        Label("CLI", first = c.agents.isEmpty())
        Pills(Say.clis.map { it to it }, f.agent) { model.edit(f.copy(agent = it)) }
        Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Field(f.model, { model.edit(f.copy(model = it)) }, "Model", Modifier.weight(1f), hint = "CLI default", keyboard = KeyboardType.Ascii, action = ImeAction.Next)
            Field(f.effort, { model.edit(f.copy(effort = it)) }, "Effort", Modifier.weight(1f), hint = "CLI default", keyboard = KeyboardType.Ascii, action = ImeAction.Done)
        }
    }
    Label("Fallback agent")
    Pills(listOf("" to "None") + Say.clis.map { it to it }, f.fallback) { model.edit(f.copy(fallback = it)) }
    Hint("Used when the CLI hits a usage limit.", Modifier.padding(top = 5.dp))
    Label("Mode")
    Pills(Form.MODES.map { it.first to it.second }, f.mode) { model.edit(f.copy(mode = it)) }
    Hint(Form.MODES.first { it.first == f.mode }.third, Modifier.padding(top = 5.dp))
    if (f.mode == "ping") Targets(model, c, f)
}

/** Agent sessions the runners see in tmux. The runner refuses to type into one without a sandbox, so that can't be picked. */
@Composable
private fun Targets(model: Model, c: Copy, f: Form) {
    Label("Session to type into")
    val found = c.today.runners.flatMap { r -> r.sessions.map { r.name to it } }
    if (found.isEmpty()) Hint("No agent session in the runners' tmux yet. Start one inside its sandbox, then look again.")
    else Rows(found) { (runner, p) ->
        val on = p.target == f.pingTarget
        Column(
            Modifier.fillMaxWidth().selectable(on, enabled = p.sandboxed, role = Role.RadioButton) { model.edit(f.copy(pingTarget = p.target, runner = runner)) }
                .background(if (on) Skin.raised else Color.Transparent).alpha(if (p.sandboxed) 1f else 0.6f).padding(horizontal = 14.dp, vertical = 10.dp),
        ) {
            Text(p.target + if (on) " · picked" else "", style = Type.strong, color = if (on) Skin.accent else Skin.text)
            Hint(listOf(p.agent, p.cwd, runner).filter { it.isNotEmpty() }.joinToString(" · "))
            if (!p.sandboxed) Hint("Not sandboxed: PingBuddy won't type into it.")
        }
    }
    if (f.pingTarget.isNotEmpty() && found.none { it.second.target == f.pingTarget }) Hint("${f.pingTarget} isn't running now.", Modifier.padding(top = 6.dp), Skin.warn)
}

@Composable
private fun Where(model: Model, c: Copy, f: Form) {
    Field(f.folder, { model.edit(f.copy(folder = it)) }, "Folder", hint = if (f.id == 0) "task-<id> in the work folder" else "task-${f.id} in the work folder", keyboard = KeyboardType.Uri, action = ImeAction.Done)
    Hint("Relative to the runner's work folder, or absolute under its allowed roots.", Modifier.padding(top = 5.dp))
    Label("Runner")
    val names = (listOf("any") + c.today.runners.map { it.name } + f.runner).filter { it.isNotEmpty() }.distinct()
    Pills(names.map { it to it }, f.runner) { model.edit(f.copy(runner = it)) }
}

@Composable
private fun Tools(model: Model, f: Form) {
    Pills(listOf(true to "The agent's own setup", false to "Only these"), f.ownTools) { model.edit(f.copy(ownTools = it)) }
    if (!f.ownTools) {
        Field(f.tools, { model.edit(f.copy(tools = it)) }, "MCP server names", Modifier.padding(top = 10.dp), hint = "smartmail, github", keyboard = KeyboardType.Ascii, action = ImeAction.Done)
        Hint("MCP servers from the runner's config, with commas between them.", Modifier.padding(top = 5.dp))
    }
}

@Composable
private fun Rules(model: Model, f: Form) {
    Card { Toggle("Task is on", "Off: no scheduled or event runs; Run now still works.", f.enabled) { model.edit(f.copy(enabled = it)) } }
    Numbers(f.timeLimit, "Time limit (min)", { model.edit(f.copy(timeLimit = it)) }, f.perDay, "Runs per day, 0 = no cap", { model.edit(f.copy(perDay = it)) })
    Numbers(f.retries, "Retries, 0 to 3", { model.edit(f.copy(retries = it)) }, f.retryDelay, "Retry after (min)", { model.edit(f.copy(retryDelay = it)) })
    Label("If the last run is still going")
    Pills(Form.OVERLAP, f.overlap) { model.edit(f.copy(overlap = it)) }
    Label("If missed while the PC was off")
    Pills(Form.MISSED, f.missed) { model.edit(f.copy(missed = it)) }
    Label("Tell me")
    Pills(Form.NOTIFY, f.notify) { model.edit(f.copy(notify = it)) }
    Hint("Counts for this phone and for mail. A question always comes through.", Modifier.padding(top = 5.dp))
    Label("Mail priority")
    Pills(Form.PRIORITY, f.priority) { model.edit(f.copy(priority = it)) }
}

@Composable
private fun Numbers(a: String, aName: String, onA: (String) -> Unit, b: String, bName: String, onB: (String) -> Unit) = Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.Bottom) {
    Field(a, onA, aName, Modifier.weight(1f), keyboard = KeyboardType.Number, action = ImeAction.Next)
    Field(b, onB, bName, Modifier.weight(1f), keyboard = KeyboardType.Number, action = ImeAction.Next)
}

@Composable
fun Label(text: String, first: Boolean = false) = Hint(text, Modifier.padding(top = if (first) 0.dp else 14.dp, bottom = 5.dp))

@Composable
private fun EventLink(model: Model, task: Task) {
    val context = LocalContext.current
    Hint("A secret link that starts a run when something POSTs JSON to it. The JSON reaches the agent as data, never as instructions.")
    val url = task.eventUrl?.let { model.store.server + it }
    if (url == null) {
        if (model.rights.canRun) Btn("Make a link", { model.direct("Link made.") { it.eventLink(task.id, true) } }, Modifier.padding(top = 8.dp))
    } else {
        Code(url)
        Wrap {
            Btn("Copy", { copy(context, url); model.say("Copied.") }, icon = Icons.Copy)
            if (model.rights.canRun) {
                Btn("Replace link", { model.direct("The old link stopped working.") { it.eventLink(task.id, true) } })
                Btn("Remove", { model.direct("Link removed.") { it.eventLink(task.id, false) } }, look = Look.Danger)
            }
        }
    }
}
