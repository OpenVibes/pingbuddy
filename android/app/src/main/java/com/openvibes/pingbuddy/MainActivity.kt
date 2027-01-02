package com.openvibes.pingbuddy

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.openvibes.pingbuddy.data.Sso
import com.openvibes.pingbuddy.data.tidyAddress
import com.openvibes.pingbuddy.logic.Item
import com.openvibes.pingbuddy.logic.Kind
import com.openvibes.pingbuddy.logic.News
import com.openvibes.pingbuddy.ui.Model
import com.openvibes.pingbuddy.ui.PingBuddyTheme
import com.openvibes.pingbuddy.ui.Root
import java.io.IOException
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val model: Model by viewModels()
    private val notifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { model.look() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Light icons on the dark ground, whatever the phone's own theme is.
        enableEdgeToEdge(SystemBarStyle.dark(0), SystemBarStyle.dark(0))
        setContent { PingBuddyTheme { Root(model, ::allow) } }
        if (savedInstanceState == null) handle(intent)
        // While the app is open it listens itself; the service does it otherwise, if switched on.
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                model.app.inFront = true
                try {
                    model.watch()
                } finally {
                    model.app.inFront = false
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handle(intent)
    }

    /** "Allow". When Android won't ask any more, its settings page opens. */
    private fun allow() {
        val asked = model.store.askedNotifications
        model.store.askedNotifications = true
        if (Build.VERSION.SDK_INT >= 33 && (!asked || shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS))) notifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        else startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName))
        model.look()
    }

    private fun handle(intent: Intent) {
        if (Sso.isAnswer(intent)) return model.backFromBrowser(Sso.answer(this, intent))
        val where = if (intent.action == NEW) "task:new" else intent.getStringExtra(EXTRA_OPEN)
        if (BuildConfig.DEBUG && hooks(intent)) return
        where?.let(model::go)
    }

    /** adb shell am start -n com.openvibes.pingbuddy/.MainActivity --es pb_server … --es pb_screen run:49 */
    private fun hooks(intent: Intent): Boolean {
        val server = intent.getStringExtra("pb_server")?.let(::tidyAddress)
        val email = intent.getStringExtra("pb_email")
        val password = intent.getStringExtra("pb_password")
        val screen = intent.getStringExtra("pb_screen")
        val ring = intent.getStringExtra("pb_ring")?.toIntOrNull()
        if (server == null && screen == null && ring == null) return false
        lifecycleScope.launch {
            if (server != null && email != null && password != null && model.book.value == null) {
                try {
                    model.signIn(server, email, password)
                } catch (e: IOException) {
                    model.say(e.message.orEmpty())
                }
            }
            screen?.let(model::go)
            if (ring != null) {
                val copy = model.app.view()
                copy.run(ring)?.let { r -> model.app.notifier.show(listOf(Item(News.kind(r, copy.task(r.taskId)) ?: Kind.Finished, r)), copy) } ?: model.say("No run $ring")
            }
        }
        return true
    }

    companion object {
        const val EXTRA_OPEN = "open"
        const val NEW = "com.openvibes.pingbuddy.NEW"
    }
}
