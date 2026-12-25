package com.openvibes.pingbuddy

import android.app.Application
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.os.Looper
import android.view.View
import android.view.WindowManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import com.openvibes.pingbuddy.ui.Model
import java.io.File
import java.time.Duration
import kotlinx.coroutines.async
import org.junit.Assert.assertTrue
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf

/** Draws the real activity to a picture, dialogs on top and in the middle, the way a phone puts its windows together. */
class Screens(private val set: String) {
    val app: TestApp = ApplicationProvider.getApplicationContext<Application>() as TestApp
    private val out = File(System.getProperty("pingbuddy.shots")!!).apply { mkdirs() }

    init {
        shadowOf(app).grantPermissions(android.Manifest.permission.POST_NOTIFICATIONS)
    }

    fun signIn() {
        val job = app.appScope.async { app.signIn(Demo.address, Demo.EMAIL, Demo.PASSWORD, "Pictures") }
        until { job.isCompleted }
        job.getCompletionExceptionOrNull()?.let { throw it }
    }

    fun sync() {
        val job = app.appScope.async { app.trySync() }
        until { job.isCompleted }
    }

    /** Lets the screen, its animations and the answers from the server come to rest. The phone's clock is made up, so the waiting is counted. */
    fun settle(millis: Int = 400) = repeat(millis / 16 + 1) {
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(16))
        Thread.sleep(12)
    }

    fun until(done: () -> Boolean) {
        for (n in 1..1000) { if (done()) return; settle(16) }
        throw AssertionError("it took too long")
    }

    /** From here on nothing reaches the server, as in a lift or a basement. */
    fun unplug() {
        val s = app.store
        s.saveSession("http://127.0.0.1:9", "gone", com.openvibes.pingbuddy.data.User(1, s.email, s.name, "owner"), s.owner)
        app.appScope.async { app.trySync() }
        until { !app.reachable.value }
    }

    fun <T> find(v: View, kind: Class<T>): T? = if (kind.isInstance(v)) kind.cast(v) else (v as? android.view.ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { find(g.getChildAt(it), kind) } }

    /** Drags the page up, as a thumb does. */
    fun scroll(dp: Int) {
        val v = windows().last()
        val d = v.resources.displayMetrics
        val x = d.widthPixels / 2f
        var y = d.heightPixels * 0.62f
        val t = android.os.SystemClock.uptimeMillis()
        fun touch(what: Int, at: Float, n: Int) = android.view.MotionEvent.obtain(t, t + n * 16L, what, x, at, 0).let { v.dispatchTouchEvent(it); it.recycle() }
        var left = dp * d.density
        while (left > 0) {
            y = d.heightPixels * 0.62f
            touch(android.view.MotionEvent.ACTION_DOWN, y, 0)
            val go = minOf(left, d.heightPixels * 0.4f)
            for (i in 1..12) { touch(android.view.MotionEvent.ACTION_MOVE, y - go * i / 12, i); settle(4) }
            touch(android.view.MotionEvent.ACTION_CANCEL, y - go, 13)
            settle(60)
            left -= go
        }
    }

    /** Taps what says [words], through what a screen reader would use. */
    fun tapText(words: String) {
        fun hit(n: SemanticsNode): SemanticsNode? {
            n.children.asReversed().firstNotNullOfOrNull(::hit)?.let { return it }
            val c = n.config
            val text = c.getOrNull(SemanticsProperties.Text)?.joinToString("") { it.text }.orEmpty() + c.getOrNull(SemanticsProperties.ContentDescription)?.joinToString("").orEmpty()
            return n.takeIf { words in text && c.contains(SemanticsActions.OnClick) }
        }
        var node: SemanticsNode? = null
        for (n in 1..60) {
            draw()          // nothing is laid out here until it is drawn
            node = nodes().asReversed().firstNotNullOfOrNull { hit(it) } ?: run { settle(60); null }
            if (node != null) break
        }
        val tap = node?.config?.getOrNull(SemanticsActions.OnClick)?.action ?: throw AssertionError("nothing to tap says \"$words\"")
        tap()
        settle(200)
    }

    /** Types into the field called [field]. */
    fun type(field: String, words: String) {
        fun hit(n: SemanticsNode, named: Boolean): SemanticsNode? {
            val here = named || field in n.config.getOrNull(SemanticsProperties.ContentDescription)?.joinToString("").orEmpty()
            return n.takeIf { here && it.config.contains(SemanticsActions.SetText) } ?: n.children.firstNotNullOfOrNull { hit(it, here) }
        }
        draw()
        val node = nodes().asReversed().firstNotNullOfOrNull { hit(it, false) } ?: throw AssertionError("no field is called \"$field\"")
        node.config[SemanticsActions.SetText].action!!(androidx.compose.ui.text.AnnotatedString(words))
        settle(60)
    }

    /** The top of the accessibility tree of every window. */
    fun nodes(): List<SemanticsNode> = windows().mapNotNull { w -> find(w, androidx.compose.ui.platform.AbstractComposeView::class.java)?.getChildAt(0) as? androidx.compose.ui.node.RootForTest }
        .map { it.semanticsOwner.rootSemanticsNode }

    /** What a thumb and a screen reader need: everything tappable is at least 48 dp and has a name. */
    fun check(where: String) {
        val d = RuntimeEnvironment.getApplication().resources.displayMetrics
        val problems = mutableListOf<String>()
        fun words(n: SemanticsNode): String {
            val c = n.config
            return listOfNotNull(
                c.getOrNull(SemanticsProperties.ContentDescription)?.joinToString(" "), c.getOrNull(SemanticsProperties.Text)?.joinToString(" ") { it.text },
            ).joinToString(" ").trim()
        }
        fun look(n: SemanticsNode) {
            val tappable = n.config.contains(SemanticsActions.OnClick) && !n.config.contains(SemanticsActions.SetText)
            val box = n.touchBoundsInRoot
            val seen = n.boundsInWindow
            // What is cut by the edge of a list is not measured.
            val whole = seen.height >= n.size.height - 1 && seen.width >= n.size.width - 1 && seen.height > 0
            if (tappable && whole) {
                if (words(n).isEmpty() && n.children.all { words(it).isEmpty() }) problems += "no name at $seen"
                if (box.height < 48 * d.density - 1 || box.width < 48 * d.density - 1) problems += "\"${words(n)}\" is ${(box.width / d.density).toInt()}x${(box.height / d.density).toInt()} dp"
            }
            n.children.forEach(::look)
        }
        nodes().forEach(::look)
        assertTrue("$where: $problems", problems.isEmpty())
    }

    fun open(work: (MainActivity, Model) -> Unit) {
        ActivityScenario.launch<MainActivity>(Intent(app, MainActivity::class.java)).use { s ->
            s.onActivity { a -> work(a, androidx.lifecycle.ViewModelProvider(a)[Model::class.java]) }
        }
    }

    @Suppress("UNCHECKED_CAST")
    private fun windows(): List<View> {
        val global = Class.forName("android.view.WindowManagerGlobal")
        val one = global.getMethod("getInstance").invoke(null)
        return (global.getDeclaredField("mViews").apply { isAccessible = true }.get(one) as List<View>).filter { it.isShown && it.width > 0 }
    }

    fun shot(name: String) {
        settle()
        draw().let { picture -> File(out, "$name-$set.png").outputStream().use { picture.compress(Bitmap.CompressFormat.PNG, 100, it) } }
    }

    private fun draw(): Bitmap {
        val m = RuntimeEnvironment.getApplication().resources.displayMetrics
        val picture = Bitmap.createBitmap(m.widthPixels, m.heightPixels, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(picture)
        for (v in windows()) {
            val p = v.layoutParams as? WindowManager.LayoutParams
            if (p != null && p.flags and WindowManager.LayoutParams.FLAG_DIM_BEHIND != 0) canvas.drawColor((p.dimAmount * 255).toInt() shl 24)
            canvas.save()
            canvas.translate((m.widthPixels - v.width) / 2f, (m.heightPixels - v.height) / 2f)
            v.draw(canvas)
            canvas.restore()
        }
        return picture
    }
}
