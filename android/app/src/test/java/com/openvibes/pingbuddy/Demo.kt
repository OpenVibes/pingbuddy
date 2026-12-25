package com.openvibes.pingbuddy

import androidx.work.Configuration
import androidx.work.WorkManager
import com.openvibes.pingbuddy.data.Api
import com.openvibes.pingbuddy.data.Lock
import com.openvibes.pingbuddy.data.PbJson
import com.openvibes.pingbuddy.data.string
import java.io.File
import java.io.RandomAccessFile
import java.net.HttpURLConnection
import java.net.URI
import java.time.Instant
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue

/** The app with a clock that can be moved, and a token kept in the open: a computer has no Android Keystore. */
class TestApp : PingBuddyApp() {
    override fun lock() = object : Lock {
        override fun lock(plain: String) = plain
        override fun unlock(stored: String) = stored
    }

    override fun now(): Instant = clock ?: Instant.now()

    override fun onCreate() {
        // Robolectric doesn't start the library's own provider.
        if (!WorkManager.isInitialized()) WorkManager.initialize(this, Configuration.Builder().build())
        super.onCreate()
    }

    companion object { var clock: Instant? = null }
}

/** The demo server `build.sh test` starts on port 8752. Without it (a run from the IDE) these tests are skipped. */
object Demo {
    const val EMAIL = "demo@example.com"
    const val PASSWORD = "demo-password-1"
    val address: String = System.getenv("PINGBUDDY_DEMO").orEmpty()

    fun needed() {
        assumeTrue("PINGBUDDY_DEMO isn't set: start it with build.sh test", address.isNotEmpty())
        val c = URI("$address/api/v1/health").toURL().openConnection() as HttpURLConnection
        c.connectTimeout = 3000
        assertEquals(200, c.responseCode)
    }

    /** The test classes run beside each other. While one changes the demo's data, no other looks at it. */
    fun <T> alone(work: () -> T): T = RandomAccessFile(File(System.getProperty("pingbuddy.shots")!!).apply { parentFile!!.mkdirs() }.resolveSibling("demo.lock"), "rw").use { f ->
        f.channel.lock().use { work() }
    }
}

/** Speaks the runner's side of the contract, so a test decides what an "agent" does. No agent is ever started. */
class Runner(api: Api) {
    private val http = OkHttpClient.Builder().readTimeout(40, java.util.concurrent.TimeUnit.SECONDS).build()
    private val token = runBlocking { api.newKey("test runner", "runner").token }

    /** What the server handed out: the run and the lease that lets this runner speak for it. */
    inner class Taken(val id: Int, val task: String, private val lease: String) {
        fun says(vararg lines: Pair<String, String>) {
            post("/runner/runs/$id/renew", "{}", lease)
            post("/runner/runs/$id/events", buildJsonObject { putJsonArray("events") { lines.forEach { (k, t) -> addJsonObject { put("kind", k); put("text", t) } } } }.toString(), lease)
        }
        fun ends(result: String, status: String = "done", error: String = "") =
            post("/runner/runs/$id/finish", buildJsonObject { put("status", status); put("result", result); put("error", error); put("session_id", "test-session-$id"); put("exit_code", if (status == "done") 0 else 1) }.toString(), lease)
    }

    /** The next queued run, or null when nothing waits. The demo's server answers a poll after 25 seconds at most. */
    fun take(): Taken? {
        val got = post("/runner/next", buildJsonObject { put("name", "studio"); putJsonArray("agents") { add("claude"); add("codex"); add("agy") }; put("slots", 9); put("busy", 0); put("version", "test") }.toString())
        val run = got["run"] as? JsonObject ?: return null
        return Taken(run["id"]!!.jsonPrimitive.content.toInt(), run["task_title"].string().orEmpty(), got["lease"].string()!!)
    }

    /** Ends whatever waits in front, until [id] is handed out. */
    fun takeRun(id: Int): Taken {
        repeat(20) {
            val got = take() ?: return@repeat
            if (got.id == id) return got
            got.ends("PINGBUDDY: quiet")
        }
        throw AssertionError("run $id was never handed out")
    }

    private fun post(path: String, body: String, lease: String? = null): JsonObject {
        val r = Request.Builder().url("${Demo.address}/api/v1$path").header("Authorization", "Bearer $token").apply { lease?.let { header("X-PingBuddy-Lease", it) } }
            .post(body.toRequestBody("application/json".toMediaType())).build()
        return http.newCall(r).execute().use { a ->
            val text = a.body!!.string()
            check(a.isSuccessful) { "$path: ${a.code} $text" }
            PbJson.parseToJsonElement(text).jsonObject
        }
    }
}
