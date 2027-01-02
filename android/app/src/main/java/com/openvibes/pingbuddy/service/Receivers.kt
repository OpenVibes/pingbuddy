package com.openvibes.pingbuddy.service

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import androidx.core.app.RemoteInput
import com.openvibes.pingbuddy.MainActivity
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.What
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Keeps the broadcast open while [work] runs, but never past the ten seconds Android gives it. */
private fun BroadcastReceiver.during(app: PingBuddyApp, work: suspend () -> Unit) {
    val pending = goAsync()
    app.appScope.launch {
        try {
            withTimeoutOrNull(8_500) { work() }
        } finally {
            pending?.finish()
        }
    }
}

/** The buttons on a notification. What was tapped is on the disk before anything is sent. */
class AnswerReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext as PingBuddyApp
        if (app.book.value == null) return
        val run = intent.getIntExtra(RUN, 0)
        val name = intent.getStringExtra(NAME).orEmpty()
        when (intent.action) {
            ANSWER -> {
                val text = (RemoteInput.getResultsFromIntent(intent)?.getCharSequence(Notifier.WORDS)?.toString() ?: intent.getStringExtra(TEXT)).orEmpty().trim()
                if (text.isEmpty()) return
                val row = app.acts().answer(run, name, text)
                app.notifier.answering(row)
                app.change(row, send = false)?.let { return app.notifier.refused(row, it) }
                during(app) { if (!app.trySync() && waits(app, row)) app.notifier.waiting(row) }
            }
            RETRY -> {
                app.notifier.seen(run)
                app.change(Row(java.util.UUID.randomUUID().toString(), What.Retry, run, title = name, at = app.now().toString()), send = false)
                during(app) { app.trySync() }
            }
            YES, NO -> {
                app.settle(intent.getStringExtra(OP).orEmpty(), intent.action == YES)
                during(app) { app.trySync() }
            }
        }
    }

    private fun waits(app: PingBuddyApp, row: Row) = app.book.value?.waiting?.value?.any { it.op == row.op } == true

    companion object {
        const val ANSWER = "com.openvibes.pingbuddy.ANSWER"
        const val RETRY = "com.openvibes.pingbuddy.RETRY"
        const val YES = "com.openvibes.pingbuddy.YES"
        const val NO = "com.openvibes.pingbuddy.NO"
        const val RUN = "run"
        const val NAME = "name"
        const val TEXT = "text"
        const val OP = "op"
    }
}

/** After a restart or an update: the 15-minute check and "Stay connected" go on, and one look at what happened meanwhile. */
class WakeReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext as PingBuddyApp
        if (app.book.value == null || !app.canUse()) return
        app.startWatching()
        during(app) { app.trySync() }
    }
}

/** The Quick Settings tile: on while everything is paused. Pausing works on the lock screen; starting agents again asks to unlock. */
class PauseTile : TileService() {
    override fun onStartListening() {
        super.onStartListening()
        draw()
    }

    private val app get() = applicationContext as PingBuddyApp

    private fun draw() {
        val tile = qsTile ?: return
        app.appScope.launch {
            withContext(Dispatchers.IO) { app.book.value?.load() }
            val c = app.view()
            val signedIn = app.book.value != null
            tile.state = when { !signedIn -> Tile.STATE_INACTIVE; !app.store.isOwner || !app.canUse() -> Tile.STATE_UNAVAILABLE; c.today.paused -> Tile.STATE_ACTIVE; else -> Tile.STATE_INACTIVE }
            tile.subtitle = when {
                !signedIn -> "Sign in first"
                !app.canUse() -> "No access"
                !app.store.isOwner -> "Owner only"
                c.today.paused -> "Nothing new starts"
                c.today.active > 0 -> "${c.today.active} running"
                else -> "Runs on schedule"
            }
            tile.updateTile()
        }
    }

    override fun onClick() {
        super.onClick()
        if (app.book.value == null) return if (isLocked) unlockAndRun(::openApp) else openApp()
        if (!app.store.isOwner || !app.canUse()) return
        val pause = !app.view().today.paused
        val go = Runnable {
            app.change(app.acts().pauseAll(pause))
            draw()
        }
        if (!pause && isLocked) unlockAndRun(go) else go.run()
    }

    @Suppress("DEPRECATION", "StartActivityAndCollapseDeprecated")
    private fun openApp() {
        val intent = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 7, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
        else startActivityAndCollapse(intent)
    }

    companion object {
        /** Android asks the tile to look again, if it is among the person's tiles. */
        fun refresh(context: Context) = runCatching { requestListeningState(context, ComponentName(context, PauseTile::class.java)) }
    }
}
