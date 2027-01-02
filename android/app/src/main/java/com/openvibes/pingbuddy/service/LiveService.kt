package com.openvibes.pingbuddy.service

import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.R
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/** "Stay connected", off unless switched on: a question rings at once, not at the next 15-minute look. */
class LiveService : Service() {
    private var job: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val app = applicationContext as PingBuddyApp
        val notification = NotificationCompat.Builder(this, Notifier.STAY)
            .setSmallIcon(R.drawable.ic_stat_buddy)
            .setContentTitle("Stay connected")
            .setContentText("A question from an agent rings at once")
            .setContentIntent(app.notifier.open("settings"))
            .setOngoing(true).setSilent(true).setShowWhen(false)
            .build()
        try {
            // Must be called even when about to stop: the system was promised a foreground service.
            startForeground(NOTIFICATION, notification, if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        } catch (_: Exception) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (app.book.value == null || !app.store.stayConnected || !app.canUse()) {
            stopSelf()
            return START_NOT_STICKY
        }
        job?.cancel()
        job = app.appScope.launch {
            app.follow()
            stopSelf()          // signed out: the next open asks to sign in
        }
        return START_STICKY
    }

    override fun onDestroy() {
        job?.cancel()
        super.onDestroy()
    }

    companion object {
        private const val NOTIFICATION = 1

        fun sync(context: Context, on: Boolean) {
            val intent = Intent(context, LiveService::class.java)
            if (!on) {
                context.stopService(intent)
                return
            }
            try {
                ContextCompat.startForegroundService(context, intent)
            } catch (_: Exception) {
                // Not allowed from the background; the next open of the app starts it.
            }
        }
    }
}
