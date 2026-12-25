package com.openvibes.pingbuddy.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.data.isPrivate
import com.openvibes.pingbuddy.data.tidyAddress
import com.openvibes.pingbuddy.logic.Say
import java.io.IOException
import kotlinx.coroutines.launch

/** The server, the email, the password. On a fresh server it makes the first account instead. */
@Composable
fun SignIn(model: Model) {
    val store = model.app.store
    val scope = rememberCoroutineScope()
    var server by rememberSaveable { mutableStateOf(store.server) }
    var email by rememberSaveable { mutableStateOf(store.email) }
    var password by remember { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var first by rememberSaveable { mutableStateOf(false) }
    var problem by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val address = tidyAddress(server)
    BackHandler(model.again) { model.notNow() }

    fun go() {
        if (busy) return
        problem = when {
            address == null -> "That isn't an address. It looks like http://100.64.0.1:8750"
            email.isBlank() || password.isEmpty() -> "Email and password, please."
            first && password.length < Say.MIN_PASSWORD -> "At least ${Say.MIN_PASSWORD} characters for the password."
            else -> ""
        }
        if (problem.isNotEmpty() || address == null) return
        busy = true
        scope.launch {
            try {
                if (!first && Api(address, null).authState().needsOwner) first = true
                else model.signIn(address, email, password, if (first) name.ifBlank { email.substringBefore('@') } else null)
            } catch (e: IOException) {
                problem = e.message.orEmpty()
            } finally {
                busy = false
            }
        }
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).systemBarsPadding().imePadding().padding(horizontal = 24.dp, vertical = 32.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Row(Modifier.padding(top = 20.dp), verticalAlignment = Alignment.CenterVertically) {
            Mark(48)
            Text("PingBuddy", style = Type.title, modifier = Modifier.padding(start = 14.dp))
        }
        Text(
            when {
                first -> "This server is new. Make the first account."
                model.again -> "Sign in again. Nothing is lost."
                else -> "Your agents, on the clock."
            },
            style = Type.body, color = Skin.muted, modifier = Modifier.padding(bottom = 8.dp),
        )
        Field(server, { server = it; first = false }, "Server address", hint = "http://100.64.0.1:8750", keyboard = KeyboardType.Uri, action = ImeAction.Next)
        if (address != null && server.length > 7 && address.startsWith("http://") && !isPrivate(address)) Hint("This address isn't on a private network, and it has no https. Others could read along.", color = Skin.bad)
        if (first) Field(name, { name = it }, "Your name", action = ImeAction.Next)
        Field(email, { email = it }, "Email", hint = "you@example.com", keyboard = KeyboardType.Email, action = ImeAction.Next)
        Field(password, { password = it }, "Password", hint = if (first) "At least ${Say.MIN_PASSWORD} characters" else null, password = true, action = ImeAction.Go, onDone = ::go)
        if (problem.isNotEmpty()) Text(problem, style = Type.body, color = Skin.bad, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Assertive })
        Btn(if (busy) "One moment…" else if (first) "Create account" else "Sign in", ::go, Modifier.fillMaxWidth().padding(top = 4.dp), Look.Primary, enabled = !busy)
        if (model.again) Btn("Not now", model::notNow, Modifier.fillMaxWidth(), Look.Quiet)
        if (store.draft(Store.SHARED).isNotEmpty() && !model.again) Hint("The text you shared is kept, and becomes a new task.")
    }
}
