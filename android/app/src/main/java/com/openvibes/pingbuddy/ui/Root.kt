package com.openvibes.pingbuddy.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.displayCutoutPadding
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.R
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.logic.Times
import kotlinx.coroutines.delay

@Composable
fun Root(model: Model, allow: () -> Unit) {
    val book by model.book.collectAsState()
    Surface(Modifier.fillMaxSize(), color = Skin.ground) {
        val open = book
        if (open == null || model.again) return@Surface SignIn(model)
        val rights by model.app.rights.collectAsState()
        if (!rights.canSee) return@Surface Waiting(model, rights)
        val c by open.view.collectAsState()
        val places = rememberSaveableStateHolder()
        // Times are said again every few seconds; everything else changes with the copy.
        var t by remember { mutableStateOf(model.app.times()) }
        LaunchedEffect(c) { while (true) { t = model.app.times(); delay(10_000) } }
        // A page that was left starts at its top the next time.
        var was by remember { mutableStateOf(emptyList<String>()) }
        LaunchedEffect(model.pages.toList()) { (was - model.pages.toSet()).forEach(places::removeState); was = model.pages.toList() }
        Box(Modifier.fillMaxSize().displayCutoutPadding()) {
            BackHandler(model.pages.isEmpty() && model.tab != Tab.Today) { model.tab = Tab.Today }
            BackHandler(model.pages.isNotEmpty()) { model.back() }
            AnimatedContent(
                model.pages.lastOrNull(), label = "page",
                transitionSpec = {
                    val on = targetState != null
                    (fadeIn(tween(180)) + slideInHorizontally(tween(220)) { if (on) it / 8 else -it / 16 }) togetherWith (fadeOut(tween(120)) + slideOutHorizontally(tween(180)) { if (on) -it / 16 else it / 8 })
                },
            ) { page ->
                places.SaveableStateProvider(page ?: "tabs") {
                    Column(Modifier.fillMaxSize().background(Skin.ground).statusBarsPadding()) {
                        val id = page?.substringAfter(':')?.toIntOrNull()
                        when {
                            page == null -> Main(model, c, t, places, allow)
                            page == "settings" -> SettingsPage(model, c, t, allow)
                            page == "trash" -> TrashPage(model, t)
                            page == "waiting" -> WaitingPage(model, t)
                            page.startsWith("run:") && id != null -> RunPage(model, c, t, id)
                            page.startsWith("agent:") && id != null -> AgentPage(model, c, t, id)
                            page.startsWith("task:") -> EditorPage(model, c, t, id ?: 0)
                        }
                    }
                }
            }
            val typing = WindowInsets.ime.getBottom(LocalDensity.current) > 0
            Toast(model, Modifier.align(Alignment.BottomCenter).navigationBarsPadding().imePadding().padding(bottom = if (typing || model.pages.lastOrNull()?.startsWith("run:") == true) 12.dp else 76.dp))
            if (model.askNotifications) AskSheet(model, allow)
        }
    }
}

@Composable
private fun Main(model: Model, c: Copy, t: Times, places: androidx.compose.runtime.saveable.SaveableStateHolder, allow: () -> Unit) {
    val typing = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    Column(Modifier.fillMaxSize().imePadding()) {
        TopBar(model)
        StateLine(model, c, t, allow)
        Box(Modifier.weight(1f)) {
            places.SaveableStateProvider(model.tab) {
                when (model.tab) {
                    Tab.Today -> TodayPage(model, c, t)
                    Tab.Agents -> AgentsPage(model, c, t)
                    Tab.Tasks -> TasksPage(model, c, t)
                    Tab.Runs -> RunsPage(model, c, t)
                }
            }
        }
        if (!typing) Tabs(model, c)
    }
}

@Composable
fun Mark(size: Int) = Image(painterResource(R.drawable.ic_launcher_foreground), null, Modifier.size(size.dp).requiredSize((size * 1.75f).dp))

@Composable
private fun TopBar(model: Model) {
    Row(Modifier.fillMaxWidth().padding(start = 14.dp, end = 6.dp).defaultMinSize(minHeight = 54.dp), verticalAlignment = Alignment.CenterVertically) {
        Mark(28)
        Text("PingBuddy", style = Type.heading, modifier = Modifier.weight(1f).padding(start = 9.dp))
        var menu by remember { mutableStateOf(false) }
        Box(Modifier.size(48.dp).clip(CircleShape).clickable(role = Role.Button) { menu = true }.semantics { contentDescription = "Menu: settings, trash, sign out" }, contentAlignment = Alignment.Center) {
            Box(Modifier.size(34.dp).clip(CircleShape).background(Skin.raised).border(1.dp, Skin.edge, CircleShape).clearAndSetSemantics {}, contentAlignment = Alignment.Center) {
                Text(model.store.name.ifEmpty { model.store.email }.take(1).uppercase(), style = Type.label)
            }
        }
        if (menu) Sheet(model.store.name.ifEmpty { "PingBuddy" }, { menu = false }) {
            MenuRow("Settings") { menu = false; model.open("settings") }
            if (model.rights.canRun) MenuRow("Trash", "Deleted tasks, for 30 days") { menu = false; model.open("trash") }
            var sure by remember { mutableStateOf(false) }
            val waits = model.book.value?.waiting?.value?.size ?: 0
            if (!sure) MenuRow("Sign out") { sure = true } else {
                Hint("Questions stop ringing on this phone." + if (waits > 0) " ${Model.count(waits, "thing")} not sent yet: kept here and sent when you sign in again." else "", Modifier.padding(top = 10.dp, bottom = 8.dp))
                Btn("Sign out", { menu = false; model.signOut() }, Modifier.fillMaxWidth(), Look.Danger)
            }
        }
    }
    Line()
}

@Composable
fun MenuRow(text: String, detail: String? = null, danger: Boolean = false, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clip(Corner).clickable(role = Role.Button, onClick = onClick).defaultMinSize(minHeight = 50.dp).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(text, style = Type.strong, color = if (danger) Skin.bad else Skin.text)
            if (detail != null) Hint(detail)
        }
        Icon(Icons.Right, null, Modifier.size(18.dp), tint = Skin.muted)
    }
}

/** Plain message when an account waits for an admin or has nothing switched on. */
fun waitingText(rights: Rights): String = when {
    rights.waiting -> "Your account is made. An admin of this server has to let you in before you can use PingBuddy."
    rights.blocked -> "Your account is blocked on this server. Ask an admin if that's a mistake."
    else -> "Your account works, but nothing is switched on for it yet. Ask an admin of this server."
}

@Composable
private fun Waiting(model: Model, rights: Rights) {
    Column(
        Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().padding(horizontal = 24.dp),
        verticalArrangement = Arrangement.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Mark(48)
            Text("PingBuddy", style = Type.title, modifier = Modifier.padding(start = 14.dp))
        }
        Spacer(Modifier.height(18.dp))
        Text(waitingText(rights), style = Type.body)
        if (model.store.email.isNotEmpty()) Hint(model.store.email, Modifier.padding(top = 8.dp))
        Spacer(Modifier.height(24.dp))
        Btn(if (model.checking) "Looking…" else "Look again", model::lookAgain, Modifier.fillMaxWidth(), Look.Primary, enabled = !model.checking)
        Spacer(Modifier.height(10.dp))
        Btn("Sign out", { model.signOut() }, Modifier.fillMaxWidth())
        model.said?.let { Text(it.text, style = Type.small, color = Skin.muted, modifier = Modifier.padding(top = 14.dp)) }
    }
}

/** Signed out, refused, offline with the age of what is shown, or not allowed to ring. Nothing when all is well. */
@Composable
private fun StateLine(model: Model, c: Copy, t: Times, allow: () -> Unit) {
    val reach by model.app.reachable.collectAsState()
    val refusal by model.app.refusedBy.collectAsState()
    when {
        model.expired -> Banner("Sign in again. Nothing is lost.", "Sign in") { model.signInAgain() }
        refusal.isNotEmpty() -> Banner(refusal, "Look again", bad = true) { model.lookAgain() }
        !reach -> Banner(if (c.isEmpty) "Can't reach the server." else "Offline. This is from ${t.ago(java.time.Instant.ofEpochMilli(c.here))}.", "Try now") { model.checkNow() }
        !model.canNotify && model.store.askedNotifications -> Banner("Questions can't ring on this phone.", "Fix it", bad = true, onClick = allow)
    }
}

@Composable
private fun Banner(text: String, action: String, bad: Boolean = false, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(Skin.raised).padding(start = 14.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(text, style = Type.small, color = if (bad) Skin.bad else Skin.text, modifier = Modifier.weight(1f).padding(vertical = 7.dp).semantics { liveRegion = LiveRegionMode.Polite })
        Btn(action, onClick, look = Look.Quiet)
    }
}

@Composable
private fun Tabs(model: Model, c: Copy) {
    Line()
    Row(Modifier.fillMaxWidth().navigationBarsPadding()) {
        val icons = mapOf(Tab.Today to Icons.Today, Tab.Agents to Icons.Agents, Tab.Tasks to Icons.Tasks, Tab.Runs to Icons.Runs)
        val asks = c.today.needsYou.size
        Tab.entries.forEach { tab ->
            val on = tab == model.tab
            val ink = if (on) Skin.accent else Skin.muted
            Column(
                Modifier.weight(1f).selectable(on, role = Role.Tab) { model.tab = tab }.defaultMinSize(minHeight = 56.dp).padding(top = 8.dp, bottom = 6.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Box {
                    Icon(icons.getValue(tab), null, Modifier.size(22.dp), tint = ink)
                    if (tab == Tab.Today && asks > 0) Box(
                        Modifier.align(Alignment.TopEnd).offset(x = 13.dp, y = (-5).dp).defaultMinSize(18.dp, 18.dp).clip(CircleShape).background(Skin.warn).padding(horizontal = 4.dp),
                        contentAlignment = Alignment.Center,
                    ) { Text("$asks", style = Type.tiny.copy(fontSize = 11.fixed()), color = Skin.ground, modifier = Modifier.semantics { contentDescription = "$asks need you" }) }
                }
                Text(tab.label, style = Type.tiny, color = ink, maxLines = 1, modifier = Modifier.padding(top = 3.dp))
            }
        }
    }
}

/** A size that doesn't grow with the font setting: for a number inside a fixed dot. */
@Composable
private fun Int.fixed() = with(LocalDensity.current) { this@fixed.dp.toSp() }

/** The line after an action: 6 seconds, with one thing to do about it. */
@Composable
private fun Toast(model: Model, modifier: Modifier) {
    val s = model.said
    LaunchedEffect(s) {
        if (s != null) {
            delay(if (s.label != null) 8_000 else 5_000)
            if (model.said == s) model.said = null
        }
    }
    // The last text stays while the line fades out.
    var last by remember { mutableStateOf(s) }
    if (s != null) last = s
    AnimatedVisibility(s != null, modifier.padding(horizontal = 12.dp), enter = fadeIn(tween(150)) + slideInVertically(tween(200)) { it / 3 }, exit = fadeOut(tween(150)) + slideOutVertically(tween(150)) { it / 3 }) {
        val show = last ?: return@AnimatedVisibility
        Row(
            Modifier.fillMaxWidth().clip(Corner).background(Skin.raised).border(1.dp, Skin.muted, Corner).padding(start = 14.dp, end = 4.dp).defaultMinSize(minHeight = 50.dp).semantics { liveRegion = LiveRegionMode.Polite },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(show.text, style = Type.strong, modifier = Modifier.weight(1f).padding(vertical = 8.dp))
            if (show.label != null) Box(Modifier.clip(Corner).clickable(role = Role.Button) { model.said = null; show.act() }.defaultMinSize(48.dp, 48.dp).padding(horizontal = 12.dp), contentAlignment = Alignment.Center) {
                Text(show.label, style = Type.strong, color = Skin.accent)
            } else IconBtn(Icons.Close, "Dismiss", { model.said = null })
        }
    }
}

/** Asked once, right after signing in: without it the app can't do its job. */
@Composable
private fun AskSheet(model: Model, allow: () -> Unit) {
    val later = { model.store.askedNotifications = true; model.look() }
    Sheet("May it ring when an agent needs you?", later) {
        Text("A question rings, and you can answer it from the notification. Failed and finished runs come silently.", style = Type.body, color = Skin.muted)
        SheetEnd("Allow", allow, "Not now", later)
    }
}
