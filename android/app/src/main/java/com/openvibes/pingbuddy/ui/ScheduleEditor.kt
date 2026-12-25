package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Preview
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.Runs
import com.openvibes.pingbuddy.logic.Form
import com.openvibes.pingbuddy.logic.Plan
import com.openvibes.pingbuddy.logic.Times
import java.time.LocalTime
import kotlinx.coroutines.delay

/** When it runs: typed in words or built from fields, always with the next five times the server works out. */
@Composable
fun ScheduleEditor(model: Model, f: Form, t: Times) {
    var typed by rememberSaveable(f.id) { mutableStateOf("") }
    var read by remember { mutableStateOf("" to false) }
    val plan = f.plan
    fun set(p: Plan) = model.edit(model.form.copy(plan = p))
    LaunchedEffect(typed) {
        if (typed.isBlank()) { read = "" to false; return@LaunchedEffect }
        delay(450)
        read = try {
            val got = model.app.api()?.parse(typed.trim()) ?: return@LaunchedEffect
            got.schedule?.let { set(model.form.plan.with(it)) }
            if (got.schedule != null) "Read as: ${got.text}" to true else got.text to false
        } catch (e: ApiError) {
            (if (e.status == 0) "Reading words needs the server." else e.message.orEmpty()) to false
        }
    }
    Field(typed, { typed = it }, "Type it", hint = "every weekday at 9:30", action = ImeAction.Done)
    if (read.first.isNotEmpty()) Hint(read.first, Modifier.padding(top = 5.dp), if (read.second) Skin.ok else Skin.muted)
    Label("Or pick")
    Pills(Plan.KINDS, plan.kind) { set(plan.copy(kind = it)) }
    Column(Modifier.padding(top = 10.dp)) {
        when (plan.kind) {
            "manual" -> Hint("Runs only when you press Run now, or when its event link is called.")
            "once" -> Once(plan, t, ::set)
            "every" -> Every(plan, ::set)
            "cron" -> {
                Field(plan.cron, { set(plan.copy(cron = it)) }, "Cron (5 fields, server time)", keyboard = KeyboardType.Ascii, action = ImeAction.Done)
                Hint("minute hour day month weekday, like 0 9 * * 1-5", Modifier.padding(top = 5.dp))
            }
            else -> {
                if (plan.kind == "weekly") Days(plan, ::set)
                if (plan.kind == "monthly") {
                    Field(plan.day, { set(plan.copy(day = it)) }, "Day of the month", Modifier.width(150.dp), keyboard = KeyboardType.Number, action = ImeAction.Done)
                    Hint("31 means the last day in shorter months.", Modifier.padding(top = 5.dp))
                }
                At(plan, ::set)
            }
        }
    }
    Next(model, plan, t)
}

@Composable
private fun Once(p: Plan, t: Times, set: (Plan) -> Unit) {
    var picking by remember { mutableStateOf("") }
    val date = Plan.date(p, t.now.atZone(t.zone).toLocalDate())
    Wrap {
        Btn(DAY.format(date), { picking = "date" })
        Btn(p.time, { picking = "time" })
    }
    if (picking == "date") PickDate(date, { picking = "" }) { set(p.copy(date = it.toString())); picking = "" }
    if (picking == "time") PickTime(clock(p.time), { picking = "" }) { set(p.copy(time = it.toString().take(5))); picking = "" }
}

private val DAY = java.time.format.DateTimeFormatter.ofPattern("EEE d MMM yyyy", java.util.Locale.ENGLISH)
private fun clock(s: String): LocalTime = runCatching { LocalTime.parse(s) }.getOrDefault(LocalTime.of(9, 0))

@Composable
private fun Every(p: Plan, set: (Plan) -> Unit) {
    var picking by remember { mutableStateOf("") }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Field(p.every, { set(p.copy(every = it)) }, "Every", Modifier.width(92.dp).padding(end = 10.dp), showLabel = false, keyboard = KeyboardType.Number, action = ImeAction.Done)
        Segmented(Plan.UNITS.keys.map { it to it }, p.unit, { set(p.copy(unit = it)) })
    }
    Toggle("Only between", "A window like 22:00 to 06:00 runs through the night.", p.between, inset = 0.dp) { set(p.copy(between = it)) }
    if (p.between) Wrap {
        Btn(p.from, { picking = "from" })
        Hint("and")
        Btn(p.to, { picking = "to" })
    }
    if (picking.isNotEmpty()) PickTime(clock(if (picking == "from") p.from else p.to), { picking = "" }) {
        val time = it.toString().take(5)
        set(if (picking == "from") p.copy(from = time) else p.copy(to = time))
        picking = ""
    }
}

@Composable
private fun Days(p: Plan, set: (Plan) -> Unit) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
    Plan.DAYS.forEach { (d, name) ->
        val on = d in p.days
        Box(
            Modifier.weight(1f).clip(Corner).toggleable(on, role = Role.Checkbox) { set(p.copy(days = if (on) p.days - d else p.days + d)) }.background(if (on) Skin.liveGround else Skin.panel)
                .border(1.dp, if (on) Skin.accent else Skin.line, Corner).defaultMinSize(minHeight = 48.dp),
            contentAlignment = Alignment.Center,
        ) { Text(name, style = Type.tiny, color = if (on) Skin.accent else Skin.muted, maxLines = 1) }
    }
}

@Composable
private fun At(p: Plan, set: (Plan) -> Unit) {
    var picking by remember { mutableIntStateOf(-1) }
    Label("At")
    Wrap {
        p.times.forEachIndexed { i, time ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Btn(time, { picking = i })
                if (p.times.size > 1) IconBtn(Icons.Close, "Remove $time", { set(p.copy(times = p.times.filterIndexed { n, _ -> n != i })) })
            }
        }
        Btn("Time", { set(p.copy(times = p.times + p.times.last())); picking = p.times.size }, look = Look.Quiet, icon = Icons.Add)
    }
    if (picking in p.times.indices) PickTime(clock(p.times[picking]), { picking = -1 }) { new -> set(p.copy(times = p.times.mapIndexed { n, was -> if (n == picking) new.toString().take(5) else was })); picking = -1 }
}

/** The server decides when things run, so it also says when: a mistake is seen before it is saved. */
@Composable
private fun Next(model: Model, plan: Plan, t: Times) {
    var got by remember { mutableStateOf<Preview?>(null) }
    var bad by remember { mutableStateOf("") }
    val schedule = plan.schedule()
    LaunchedEffect(schedule) {
        delay(220)
        try {
            got = model.app.api()?.preview(schedule)
            bad = ""
        } catch (e: ApiError) {
            got = null
            bad = if (e.status == 0) "The next times need the server, and it can't be reached." else e.message.orEmpty()
        }
    }
    Card(Modifier.padding(top = 14.dp), if (bad.isEmpty()) Skin.line else Skin.badEdge) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 11.dp).semantics { liveRegion = LiveRegionMode.Polite }) {
            Hint("Next 5 runs")
            val p = got
            if (bad.isNotEmpty()) Text(bad, style = Type.small, color = Skin.bad)
            if (p != null) {
                Text(p.text, style = Type.strong)
                if (p.next.isEmpty()) Hint(if (plan.kind == "manual") "No scheduled runs." else "No more runs: the time has passed.")
                p.next.forEach { ts ->
                    val at = Times.instant(ts) ?: return@forEach
                    Row(Modifier.padding(top = 4.dp)) {
                        Text("${t.day(at)}  ${t.clock(at)}", style = Type.small, modifier = Modifier.weight(1f))
                        Hint(t.until(ts))
                    }
                }
            }
        }
    }
}
