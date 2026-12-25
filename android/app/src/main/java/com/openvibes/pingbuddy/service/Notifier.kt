package com.openvibes.pingbuddy.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.RemoteInput
import androidx.core.content.ContextCompat
import com.openvibes.pingbuddy.MainActivity
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.R
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Row
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Choices
import com.openvibes.pingbuddy.logic.Item
import com.openvibes.pingbuddy.logic.Kind
import com.openvibes.pingbuddy.logic.Markdown
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Times

class Notifier(private val app: PingBuddyApp) {
    private val manager = NotificationManagerCompat.from(app)
    private val system = app.getSystemService(NotificationManager::class.java)

    fun createChannels() {
        fun channel(id: String, name: String, about: String, importance: Int, more: NotificationChannel.() -> Unit = {}) =
            system.createNotificationChannel(NotificationChannel(id, name, importance).apply { description = about; more() })
        channel(NEEDS, "Needs you", "An agent asks something and waits for your answer", NotificationManager.IMPORTANCE_HIGH) { enableVibration(true) }
        channel(FAILED, "Failed", "A run failed, timed out or hit a usage limit. Silent", NotificationManager.IMPORTANCE_LOW)
        channel(FINISHED, "Finished", "Results, by each task's own “Tell me” rule. Silent", NotificationManager.IMPORTANCE_LOW)
        channel(LATER, "Not sent", "What you did without a connection and has to be asked again", NotificationManager.IMPORTANCE_LOW)
        channel(STAY, "Stay connected", "Shown while the phone keeps listening", NotificationManager.IMPORTANCE_MIN) { setShowBadge(false) }
    }

    fun allowed(): Boolean = manager.areNotificationsEnabled() && system.getNotificationChannel(NEEDS)?.importance != NotificationManager.IMPORTANCE_NONE && permitted()
    private fun permitted() = Build.VERSION.SDK_INT < 33 || ContextCompat.checkSelfPermission(app, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    // ---- news

    fun show(items: List<Item>, copy: Copy) {
        if (items.isEmpty()) return
        for (kind in Kind.entries) {
            val some = items.filter { it.kind == kind }
            some.takeLast(MOST).forEach { post(kind, it.run, copy) }
            if (some.isNotEmpty()) group(kind)
        }
    }

    private fun post(kind: Kind, r: Run, copy: Copy) {
        val name = Say.title(r, copy)
        val built = base(channel(kind)).setGroup(channel(kind)).setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .setWhen(Times.instant(r.finishedAt)?.toEpochMilli() ?: System.currentTimeMillis()).setShowWhen(true)
            .setContentIntent(open("run:${r.id}")).setOnlyAlertOnce(true).setSilent(app.inFront)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
        built.extras.putInt(RUN, r.id)
        built.extras.putString(NAME, name)
        when (kind) {
            Kind.Needs -> ask(built, r, name)
            Kind.Failed -> built.setContentTitle("$name " + when (r.status) { "timeout" -> "timed out"; "limited" -> "hit a usage limit"; else -> "failed" })
                .setContentText(Say.outcome(r)).setStyle(NotificationCompat.BigTextStyle().bigText(r.error.ifEmpty { Say.outcome(r) }.take(600))).setAutoCancel(true)
                .addAction(0, "Try again", send(AnswerReceiver.RETRY, r, name))
            Kind.Finished -> built.setContentTitle(name).setContentText(plain(Say.outcome(r)))
                .setStyle(NotificationCompat.BigTextStyle().bigText(plain(r.result).ifEmpty { "Done." }.take(600))).setAutoCancel(true)
        }
        put(tag(r.id), id(kind), built.build())
    }

    /**
     * The question with its answers as buttons, and Reply. A phone in a pocket must not answer by itself, so they ask for the
     * screen lock first. The question stays until it is answered, here or anywhere else.
     */
    private fun ask(built: NotificationCompat.Builder, r: Run, name: String) {
        val question = r.question.ifEmpty { "The agent asked for your decision." }
        val choices = Choices.of(question)
        built.setContentTitle("$name needs you").setContentText(Say.firstLine(question)).setStyle(NotificationCompat.BigTextStyle().bigText(question))
            .setPriority(NotificationCompat.PRIORITY_HIGH).setCategory(NotificationCompat.CATEGORY_MESSAGE).setAutoCancel(false)
        val buttons = choices.takeIf { it.size <= 2 }.orEmpty()
        buttons.forEach { c ->
            built.addAction(NotificationCompat.Action.Builder(0, Choices.label(c), send(AnswerReceiver.ANSWER, r, name, c)).setAuthenticationRequired(true).build())
        }
        val words = RemoteInput.Builder(WORDS).setLabel("Your answer").apply { if (buttons.isEmpty() && choices.isNotEmpty()) setChoices(choices.toTypedArray()) }.build()
        built.addAction(
            NotificationCompat.Action.Builder(0, "Reply", send(AnswerReceiver.ANSWER, r, name, typed = true)).addRemoteInput(words)
                .setSemanticAction(NotificationCompat.Action.SEMANTIC_ACTION_REPLY).setAllowGeneratedReplies(false).setAuthenticationRequired(true).build(),
        )
    }

    /** Several of one kind sit under one line that counts them. */
    private fun group(kind: Kind, gone: Set<Int> = emptySet()) {
        val up = showing(kind).filterNot { it.first in gone }
        if (up.size < 2) return manager.cancel(id(kind) + SUMMARY)
        val names = up.map { it.second }
        val built = base(channel(kind)).setGroup(channel(kind)).setGroupSummary(true).setGroupAlertBehavior(NotificationCompat.GROUP_ALERT_CHILDREN)
            .setContentTitle(when (kind) { Kind.Needs -> "${up.size} questions"; Kind.Failed -> "${up.size} runs failed"; Kind.Finished -> "${up.size} results" })
            .setContentText(names.distinct().joinToString(", ")).setSilent(true).setAutoCancel(true).setContentIntent(open("today"))
            .setStyle(NotificationCompat.InboxStyle().also { s -> names.take(6).forEach(s::addLine) })
        put(null, id(kind) + SUMMARY, built.build())
    }

    // ---- after an answer from the shade

    /** Takes the question's place at once: Android keeps its "sending" circle until the same notification changes. */
    fun answering(row: Row) = answered(row, "Sending…", 0)
    fun waiting(row: Row) = answered(row, "It goes out when your server can be reached.", 0)

    fun sent(row: Row) {
        if (row.what == What.Answer && system.activeNotifications.any { it.tag == tag(row.target) && it.id == id(Kind.Needs) }) answered(row, "Sent.", 4_000)
    }

    private fun answered(row: Row, state: String, gone: Long) {
        val built = base(NEEDS).setContentTitle("${row.title}: $state").setContentText(row.text).setStyle(NotificationCompat.BigTextStyle().bigText("You answered: ${row.text}"))
            .setSilent(true).setOnlyAlertOnce(true).setAutoCancel(true).setContentIntent(open("run:${row.target}")).setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
        if (gone > 0) built.setTimeoutAfter(gone)
        put(tag(row.target), id(Kind.Needs), built.build())
        group(Kind.Needs, setOf(row.target))
    }

    fun refused(row: Row, why: String) {
        if (row.what == What.Answer) manager.cancel(tag(row.target), id(Kind.Needs))
        put(row.op, OPS, base(LATER).setContentTitle("Not sent: ${Say.waits(row).replaceFirstChar(Char::lowercase)}").setContentText(why)
            .setStyle(NotificationCompat.BigTextStyle().bigText(why + if (row.text.isEmpty()) "" else "\n\n${row.text}")).setAutoCancel(true).setContentIntent(open("waiting")).build())
    }

    fun stillWanted(row: Row) = put(row.op, OPS, base(LATER).setContentTitle(Say.stillWanted(row))
        .setContentText("You asked at ${Times.instant(row.at)?.let(app.times()::clock) ?: "an earlier time"}, and it couldn't be sent then.").setAutoCancel(true).setContentIntent(open("waiting"))
        .addAction(0, Say.go(row), settle(row, true)).addAction(0, "No", settle(row, false)).build())

    fun cancelOp(op: String) = manager.cancel(op, OPS)

    // ---- taking away

    /** Questions that are open; every other one was answered elsewhere. */
    fun keepOnly(open: Set<Int>) = take(Kind.Needs, showing(Kind.Needs).map { it.first }.filterNot { it in open })

    /** Its page was opened. A question stays until it is answered. */
    fun seen(run: Int) = listOf(Kind.Failed, Kind.Finished).forEach { take(it, listOf(run)) }

    private fun take(kind: Kind, runs: List<Int>) {
        if (runs.isEmpty()) return
        runs.forEach { manager.cancel(tag(it), id(kind)) }
        group(kind, runs.toSet())
    }

    /** Answered inside the app. */
    fun answeredHere(run: Int) = take(Kind.Needs, listOf(run))

    fun cancelAll() = manager.cancelAll()

    /** The runs whose notification of this kind is up, with their names. */
    private fun showing(kind: Kind): List<Pair<Int, String>> = system.activeNotifications.filter { it.id == id(kind) }
        .mapNotNull { n -> n.notification.extras.takeIf { it.containsKey(RUN) }?.let { it.getInt(RUN) to it.getString(NAME).orEmpty() } }

    // ---- plumbing

    private fun base(channel: String) = NotificationCompat.Builder(app, channel).setSmallIcon(R.drawable.ic_stat_buddy).setColor(TANGERINE)
    private fun tag(run: Int) = "run:$run"
    private fun channel(kind: Kind) = when (kind) { Kind.Needs -> NEEDS; Kind.Failed -> FAILED; Kind.Finished -> FINISHED }
    private fun id(kind: Kind) = 10 + kind.ordinal

    /** Markdown without its signs, for a place that can't draw it. */
    private fun plain(text: String) = text.lines().joinToString("\n") { line -> Markdown.inline(line.replace(Regex("""^#{1,6}\s+"""), "")).joinToString("") { it.text } }.trim()

    fun open(where: String): PendingIntent = PendingIntent.getActivity(
        app, 0, Intent(app, MainActivity::class.java).putExtra(MainActivity.EXTRA_OPEN, where).setData(uri("open", where))
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_NEW_TASK), FIXED,
    )

    private fun send(what: String, r: Run, name: String, text: String = "", typed: Boolean = false): PendingIntent = PendingIntent.getBroadcast(
        app, 0, Intent(app, AnswerReceiver::class.java).setAction(what).putExtra(AnswerReceiver.RUN, r.id).putExtra(AnswerReceiver.NAME, name).putExtra(AnswerReceiver.TEXT, text)
            .setData(uri(if (typed) "typed" else "send", "${r.id}/$text")).addFlags(Intent.FLAG_RECEIVER_FOREGROUND),
        // Android writes the typed words into the intent, so that one has to stay open. It names its receiver, so nobody else gets it.
        if (typed) PendingIntent.FLAG_UPDATE_CURRENT or (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0) else FIXED,
    )

    private fun settle(row: Row, yes: Boolean): PendingIntent = PendingIntent.getBroadcast(
        app, 0, Intent(app, AnswerReceiver::class.java).setAction(if (yes) AnswerReceiver.YES else AnswerReceiver.NO).putExtra(AnswerReceiver.OP, row.op)
            .setData(uri(if (yes) "yes" else "no", row.op)).addFlags(Intent.FLAG_RECEIVER_FOREGROUND), FIXED,
    )

    private fun uri(what: String, key: String) = Uri.parse("pingbuddy:$what/" + Uri.encode(key))

    private fun put(tag: String?, id: Int, n: Notification) {
        if (!permitted()) return
        try {
            manager.notify(tag, id, n)
        } catch (_: SecurityException) {
            // Notifications were switched off a moment ago.
        }
    }

    companion object {
        const val NEEDS = "needs_you"
        const val FAILED = "failed"
        const val FINISHED = "finished"
        const val LATER = "later"
        const val STAY = "stay"
        const val WORDS = "words"
        private const val RUN = "pingbuddy.run"
        private const val NAME = "pingbuddy.name"
        private const val SUMMARY = 10
        private const val OPS = 40
        private const val MOST = 10
        private const val TANGERINE = 0xFFFF8A3D.toInt()
        private const val FIXED = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    }
}
