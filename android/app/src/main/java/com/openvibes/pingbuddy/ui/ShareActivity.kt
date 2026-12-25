package com.openvibes.pingbuddy.ui

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import com.openvibes.pingbuddy.MainActivity
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.data.Store

/** Text shared from another app: it becomes the prompt of a new task, which opens for the rest. */
class ShareActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val words = words(intent)
        if (savedInstanceState == null && words.isNotEmpty()) {
            val store = (application as PingBuddyApp).store
            store.keepDraft(Store.SHARED, listOf(store.draft(Store.SHARED), words).filter { it.isNotBlank() }.joinToString("\n\n"))
            startActivity(Intent(this, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, "task:new").addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP))
        }
        finish()
    }

    companion object {
        /** Subject and text. A subject that the text already starts with isn't said twice. */
        fun words(intent: Intent): String {
            val subject = intent.getStringExtra(Intent.EXTRA_SUBJECT)?.trim().orEmpty()
            val text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()?.trim().orEmpty()
            return if (text.startsWith(subject)) text else listOf(subject, text).filter { it.isNotEmpty() }.joinToString("\n")
        }
    }
}
