package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Agent
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runs
import com.openvibes.pingbuddy.data.Task
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times
import kotlinx.coroutines.launch

/** What the list is narrowed to. */
private data class Filter(val task: Int? = null, val agent: Int? = null, val status: String = "", val trigger: String = "") {
    val query get() = mapOf("task_id" to task, "agent" to agent, "status" to status.ifEmpty { null }, "trigger" to trigger.ifEmpty { null })
    val count get() = query.values.count { it != null }
}

/** A list of runs that is read page by page, and kept so the first page is there without a connection. */
class RunList(private val model: Model, private val name: String?, private val query: Map<String, Any?>, private val size: Int) {
    var runs by mutableStateOf<List<Run>?>(null)
        private set
    var more by mutableStateOf(false)
        private set
    var away by mutableStateOf(false)
        private set
    var refused by mutableStateOf("")
        private set
    private var paged = false

    /** The first page, again. Pages that were added stay. */
    suspend fun load() {
        val book = model.book.value ?: return
        if (runs == null && name != null) kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { book.list(name) }?.let { runs = it.runs }
        try {
            val page = model.app.api()?.runs(query + ("limit" to size)) ?: return
            val last = page.runs.lastOrNull()?.id ?: 0
            runs = page.runs + if (paged) runs.orEmpty().filter { it.id < last } else emptyList()
            if (!paged) more = page.hasMore
            away = false
            refused = ""
            if (name != null) kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { runCatching { book.keepList(name, page) } }
        } catch (e: ApiError) {
            if (e.refused) refused = e.message.orEmpty() else away = true
        }
    }

    suspend fun older() {
        try {
            val page = model.app.api()?.runs(query + mapOf("limit" to size, "before" to runs?.lastOrNull()?.id)) ?: return
            paged = true
            runs = runs.orEmpty() + page.runs
            more = page.hasMore
        } catch (e: ApiError) {
            model.say(if (e.status == 0) "Older runs need the server." else e.message.orEmpty())
        }
    }
}

@Composable
fun RunsPage(model: Model, c: Copy, t: Times) {
    var filter by remember { mutableStateOf(Filter()) }
    var picking by remember { mutableStateOf(false) }
    val list = remember(filter) { RunList(model, if (filter.count == 0) "runs" else null, filter.query, 50) }
    LaunchedEffect(list, c.here) { list.load() }
    val scope = rememberCoroutineScope()
    // Never looked at before and offline: what Today knows is better than nothing.
    val runs = list.runs ?: c.today.recent.takeIf { list.away && filter.count == 0 && it.isNotEmpty() }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(start = 14.dp, end = 14.dp, bottom = 90.dp)) {
        item("head") {
            Row(Modifier.fillMaxWidth().padding(top = 10.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Heading("Runs", Modifier.weight(1f), Skin.text, Type.title)
                Btn(if (filter.count == 0) "Filter" else "Filter · ${filter.count}", { picking = true })
            }
        }
        when {
            list.refused.isNotEmpty() -> item("refused") { Hint(list.refused, color = Skin.bad) }
            runs == null -> item("wait") { Hint(if (list.away) "These runs need the server, and it can't be reached." else "One moment…") }
            runs.isEmpty() -> item("none") { Hint(if (filter.count > 0) "No runs match these filters." else "No runs yet.") }
            else -> itemsIndexed(runs, { _, r -> r.id }) { i, r ->
                val top = i == 0
                val end = i == runs.lastIndex
                val shape = RoundedCornerShape(if (top) 6.dp else 0.dp, if (top) 6.dp else 0.dp, if (end) 6.dp else 0.dp, if (end) 6.dp else 0.dp)
                Column(Modifier.clip(shape).background(Skin.panel)) {
                    if (!top) Line()
                    RunLine(model, c, t, r)
                }
            }
        }
        if (list.more) item("more") { Box(Modifier.fillMaxWidth().padding(8.dp), contentAlignment = Alignment.Center) { Btn("Older runs", { scope.launch { list.older() } }, look = Look.Quiet) } }
    }
    if (picking) Sheet("Filter", { picking = false }) {
        Hint("Status", Modifier.padding(bottom = 5.dp))
        Pills(listOf("" to "Any") + listOf("needs_you", "done", "failed", "timeout", "limited", "stopped", "skipped").map { it to Say.chip(it).first }, filter.status) { filter = filter.copy(status = it) }
        if (c.tasks.isNotEmpty()) {
            Hint("Task", Modifier.padding(top = 14.dp, bottom = 5.dp))
            Pills(listOf<Pair<Int?, String>>(null to "All") + c.tasks.map { it.id to it.title }, filter.task) { filter = filter.copy(task = it) }
        }
        if (c.agents.isNotEmpty()) {
            Hint("Agent", Modifier.padding(top = 14.dp, bottom = 5.dp))
            Pills(listOf<Pair<Int?, String>>(null to "All") + c.agents.map { it.id to it.name }, filter.agent) { filter = filter.copy(agent = it) }
        }
        Hint("Started", Modifier.padding(top = 14.dp, bottom = 5.dp))
        Pills(listOf("" to "Any") + listOf("schedule", "manual", "event", "message", "mail", "retry").map { it to Say.trigger.getValue(it).replaceFirstChar(Char::uppercase) }, filter.trigger) { filter = filter.copy(trigger = it) }
        SheetEnd("Show", { picking = false }, "Clear", { filter = Filter(); picking = false })
    }
}
