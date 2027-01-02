package com.openvibes.pingbuddy.ui

import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.BuildConfig
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Runs
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.service.LiveService

@Composable
fun SettingsPage(model: Model, c: Copy, t: Times, allow: () -> Unit) {
    Header("Settings", model::back)
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(horizontal = 14.dp).navigationBarsPadding().padding(bottom = 80.dp)) {
        ThisPhone(model, c, t, allow)
        if (model.isOwner) {
            Section("Runs")
            Card { Toggle("Pause all", "Nothing new starts; running ones go on. Also as a tile in Quick Settings.", c.today.paused) { model.act(model.app.acts().pauseAll(it)) } }
        }
        Hint("Runners, the mail link, pings and quiet hours are set in the web app. Times are in the server's zone, ${c.today.tz.replace('_', ' ')}.", Modifier.padding(top = 10.dp))
        if (model.rights.canAgents) KeysPart(model, t)
        Account(model)
        Column(Modifier.fillMaxWidth().padding(top = 34.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Mark(40)
            Text("PingBuddy", style = Type.heading, modifier = Modifier.padding(top = 8.dp))
            Hint("Your agents, on the clock.")
            Hint("Version ${BuildConfig.VERSION_NAME}")
        }
    }
}

/** Whether a question can reach you here, said plainly. */
@Composable
private fun ThisPhone(model: Model, c: Copy, t: Times, allow: () -> Unit) {
    val context = LocalContext.current
    var stay by remember { mutableStateOf(model.store.stayConnected) }
    Section("Notifications on this phone")
    Card {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 12.dp)) {
            Text(
                when { !model.canNotify -> "Questions can't ring on this phone."; stay -> "Questions ring at once."; else -> "Questions ring within about 15 minutes." },
                style = Type.strong, color = if (model.canNotify) Skin.ok else Skin.bad,
            )
            Hint(if (c.isEmpty) "The server wasn't reached yet." else "Last looked ${t.ago(java.time.Instant.ofEpochMilli(c.here))}.", Modifier.padding(top = 3.dp))
            if (!model.canNotify) Btn("Allow notifications", allow, Modifier.padding(top = 10.dp), Look.Primary)
        }
        Line()
        Toggle("Stay connected", "Instant while this is on; otherwise every 15 minutes. Uses some battery and shows a quiet notification.", stay) { on ->
            stay = on
            model.store.stayConnected = on
            LiveService.sync(context, on)
        }
        Line()
        MenuPad("Sound and vibration", "Android's settings for Needs you, Failed and Finished") {
            context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
        }
        if (Build.MANUFACTURER.lowercase() in setOf("xiaomi", "samsung", "oppo", "vivo", "oneplus", "realme", "huawei", "honor")) {
            Line()
            MenuPad("Battery", "Set PingBuddy to “Unrestricted”, or this phone may hold questions back") { context.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS)) }
        }
    }
}

@Composable
private fun MenuPad(text: String, detail: String, onClick: () -> Unit) = Column(Modifier.padding(horizontal = 14.dp)) { MenuRow(text, detail, onClick = onClick) }
