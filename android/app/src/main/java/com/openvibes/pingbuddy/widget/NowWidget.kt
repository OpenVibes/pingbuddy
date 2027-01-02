package com.openvibes.pingbuddy.widget

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.lazy.LazyColumn
import androidx.glance.appwidget.provideContent
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.openvibes.pingbuddy.MainActivity
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.R
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.ui.Skin
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext

/** What needs you, what runs and what runs next, on the home screen. */
class NowWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val app = context.applicationContext as PingBuddyApp
        app.book.value?.let { b -> withContext(Dispatchers.IO) { b.load() } }
        provideContent {
            val book by app.book.collectAsState()
            val rights by app.rights.collectAsState()
            val c by (book?.view ?: none).collectAsState()
            Now(c, book != null, rights, app.times())
        }
    }

    private companion object { val none = MutableStateFlow(Copy()) }
}

class NowWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget = NowWidget()
}

private data class Entry(val title: String, val about: String, val ink: Color, val where: String)

private fun open(context: Context, where: String) = actionStartActivity(
    Intent(context, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, where).setData(Uri.parse("pingbuddy:widget/" + Uri.encode(where)))
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP),
)

@Composable
private fun Now(c: Copy, signedIn: Boolean, rights: Rights, t: Times) {
    val context = LocalContext.current
    val asks = c.today.needsYou.size
    val entries = c.today.needsYou.map { Entry(Say.title(it, c), Say.firstLine(it.question).ifEmpty { "Needs you" }, Skin.warn, "run:${it.id}") } +
        c.today.running.map { Entry(Say.title(it, c), it.startedAt?.let { at -> "Running since ${t.at(at)}" } ?: Say.chip(it).first, Skin.accent, "run:${it.id}") } +
        c.today.next.take(3).map { Entry(it.task.title, "Next ${t.at(it.at)}", Skin.muted, "task:${it.task.id}") }
    Column(GlanceModifier.fillMaxSize().background(Skin.panel).cornerRadius(18.dp).padding(horizontal = 14.dp)) {
        Row(GlanceModifier.fillMaxWidth().clickable(open(context, "today")).padding(vertical = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Image(ImageProvider(R.drawable.ic_launcher_foreground), null, GlanceModifier.size(26.dp))
            Text(
                when { !signedIn || !rights.canSee -> "PingBuddy"; asks > 0 -> "$asks need${if (asks == 1) "s" else ""} you"; c.today.paused -> "All runs are paused"; c.today.active > 0 -> "${c.today.active} running"; else -> "Nothing needs you" },
                GlanceModifier.defaultWeight().padding(start = 6.dp), maxLines = 1, style = TextStyle(color = ColorProvider(if (asks > 0 && rights.canSee) Skin.warn else Skin.text), fontSize = 15.sp, fontWeight = FontWeight.Bold),
            )
            if (signedIn && rights.canSee && !c.isEmpty) Text(t.clock(java.time.Instant.ofEpochMilli(c.here)), style = TextStyle(color = ColorProvider(Skin.muted), fontSize = 12.sp))
        }
        when {
            !signedIn -> Note("Open PingBuddy to sign in.")
            !rights.canSee -> Note(if (rights.waiting) "Waiting for an admin to let you in." else "Nothing is switched on for your account yet.")
            entries.isEmpty() -> Note("Nothing is scheduled.")
            else -> LazyColumn(GlanceModifier.defaultWeight()) {
                items(entries.size, { (entries[it].where + entries[it].about).hashCode().toLong() }) { i ->
                    val e = entries[i]
                    Column(GlanceModifier.fillMaxWidth().padding(vertical = 6.dp).clickable(open(context, e.where))) {
                        Text(e.title, maxLines = 1, style = TextStyle(color = ColorProvider(Skin.text), fontSize = 14.sp, fontWeight = FontWeight.Medium))
                        Text(e.about, maxLines = 2, style = TextStyle(color = ColorProvider(e.ink), fontSize = 12.sp))
                    }
                }
            }
        }
    }
}

@Composable
private fun Note(words: String) = Text(words, style = TextStyle(color = ColorProvider(Skin.muted), fontSize = 13.sp))
