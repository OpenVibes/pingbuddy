package com.openvibes.pingbuddy.ui

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.PersistableBundle
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.Key
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.logic.Times
import java.io.IOException

/** Browser page for managing people (admins) or the person's own account. */
fun peoplePath(rights: Rights): String = if (rights.admin) "/app/#/settings/people" else "/app/#/settings/account"

private val scopes = listOf(
    Triple("full", "Everything", "Can make, change and run tasks, and answer questions."), Triple("read", "Read", "Can look at everything, changes nothing."),
    Triple("runner", "Runner", "Only for the runner on your computer, which starts the agents."),
)

/** Keys for the owner's agents. They live on the server only. */
@Composable
fun KeysPart(model: Model, t: Times) {
    var keys by remember { mutableStateOf<List<Key>?>(null) }
    var away by remember { mutableStateOf(false) }
    var refused by remember { mutableStateOf("") }
    var again by remember { mutableIntStateOf(0) }
    var making by remember { mutableStateOf(false) }
    var token by remember { mutableStateOf("") }
    var removing by remember { mutableStateOf<Key?>(null) }
    LaunchedEffect(again) {
        try {
            keys = model.app.api()?.keys().orEmpty()
            away = false
            refused = ""
        } catch (e: ApiError) {
            if (e.refused) refused = e.message.orEmpty() else away = true
        } catch (_: IOException) {
            away = true
        }
    }
    Section("Keys")
    Card {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp)) {
            if (refused.isNotEmpty()) Hint(refused, color = Skin.bad)
            else {
                keys?.forEach { k ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(k.name, style = Type.strong)
                            Hint((scopes.firstOrNull { it.first == k.scope }?.second ?: k.scope) + " · " + (k.lastUsedAt?.let { "last used ${t.ago(it)}" } ?: "never used"))
                        }
                        Btn("Remove", { removing = k }, look = Look.Danger)
                    }
                }
                if (away) Hint("The keys are on the server, and it can't be reached.") else if (keys?.isEmpty() == true) Hint("No keys yet.")
                Btn("New key", { making = true }, Modifier.padding(top = 6.dp), icon = Icons.Add, enabled = !away)
            }
        }
    }
    removing?.let { k ->
        Sheet("Remove ${k.name}?", { removing = null }) {
            Text("That key stops working right away.", style = Type.body, color = Skin.muted)
            SheetEnd("Remove", { removing = null; model.direct("Removed.") { it.deleteKey(k.id); again++ } }, "Keep", { removing = null })
        }
    }
    if (making) {
        var name by remember { mutableStateOf("") }
        var scope by remember { mutableStateOf("full") }
        Sheet("New key", { making = false }) {
            Field(name, { name = it }, "Name", hint = "Claude Code", action = ImeAction.Done)
            Hint("What it may do", Modifier.padding(top = 14.dp, bottom = 5.dp), Skin.muted)
            Pills(scopes.map { it.first to it.second }, scope) { scope = it }
            Hint(scopes.first { it.first == scope }.third, Modifier.padding(top = 6.dp))
            SheetEnd("Create key", {
                making = false
                model.direct { token = it.newKey(name.trim().ifEmpty { "Agent" }, scope).token; again++ }
            }, "Cancel", { making = false })
        }
    }
    if (token.isNotEmpty()) Sheet("Your key", { token = "" }) {
        val context = LocalContext.current
        val command = "claude mcp add --transport http pingbuddy ${model.store.server}/mcp --header \"Authorization: Bearer $token\""
        Text("You won't see this key again.", style = Type.body)
        Code(token)
        Btn("Copy", { copy(context, token) })
        Hint("Connect Claude Code", Modifier.padding(top = 14.dp), Skin.muted)
        Code(command)
        Btn("Copy command", { copy(context, command) })
        SheetEnd("Done", { token = "" }, "Close", { token = "" })
    }
}

@Composable
fun Code(text: String) = SelectionContainer(Modifier.padding(vertical = 8.dp)) {
    Text(text, style = Type.small.copy(fontFamily = FontFamily.Monospace), modifier = Modifier.fillMaxWidth().clip(Corner).background(Skin.raised).padding(12.dp))
}

/** Marked as secret, so Android's clipboard preview doesn't show it. */
fun copy(context: Context, text: String) {
    val clip = ClipData.newPlainText("PingBuddy", text)
    clip.description.extras = PersistableBundle().apply { putBoolean(if (android.os.Build.VERSION.SDK_INT >= 33) ClipDescription.EXTRA_IS_SENSITIVE else "android.content.extra.IS_SENSITIVE", true) }
    context.getSystemService(ClipboardManager::class.java).setPrimaryClip(clip)
}

@Composable
fun Account(model: Model) {
    val store = model.store
    val context = LocalContext.current
    var name by remember { mutableStateOf(store.name) }
    var current by remember { mutableStateOf("") }
    var new by remember { mutableStateOf("") }
    var changing by remember { mutableStateOf(false) }
    var leaving by remember { mutableStateOf(false) }
    Section("Account")
    Card {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
            Text(store.email, style = Type.body)
            Hint(store.server, Modifier.padding(bottom = 12.dp))
            Field(name, { name = it }, "Name", action = ImeAction.Done)
            if (name.trim() != store.name && name.isNotBlank()) Btn("Save name", { model.direct("Saved.") { it.rename(name.trim()); store.saveName(name.trim()) } }, Modifier.padding(top = 6.dp))
            Wrap(Modifier.padding(top = 12.dp)) {
                Btn("People and account", {
                    val url = store.server + peoplePath(model.rights)
                    try {
                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    } catch (_: ActivityNotFoundException) {
                        model.say("This phone has no browser.")
                    }
                })
                Btn("Change password", { changing = true })
                Btn("Sign out everywhere", { leaving = true }, look = Look.Danger)
            }
        }
    }
    if (changing) Sheet("Change password", { changing = false }) {
        Field(current, { current = it }, "Current password", password = true, action = ImeAction.Next)
        Field(new, { new = it }, "New password", Modifier.padding(top = 12.dp), hint = "At least 10 characters", password = true, action = ImeAction.Done)
        SheetEnd("Change password", {
            model.direct("Password changed.") { it.password(current, new); current = ""; new = "" }
            changing = false
        }, "Cancel", { changing = false }, enabled = current.isNotEmpty() && new.length >= 10)
    }
    if (leaving) Sheet("Sign out everywhere?", { leaving = false }) {
        Text("Every browser and phone has to sign in again, this one too. Questions stop ringing on this phone.", style = Type.body, color = Skin.muted)
        SheetEnd("Sign out everywhere", { leaving = false; model.signOut(everywhere = true) }, "Cancel", { leaving = false })
    }
}
