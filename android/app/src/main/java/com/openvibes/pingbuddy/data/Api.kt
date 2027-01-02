package com.openvibes.pingbuddy.data

import java.io.IOException
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.put
import okhttp3.ConnectionPool
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody

/** [status] 0 means no answer at all, -1 one this app can't read. */
class ApiError(val status: Int, message: String) : IOException(message) {
    val signedOut get() = status == 401
    val refused get() = status == 403

    /** Worth trying again later: no answer, signed out, too busy, or the server is unwell. */
    val passing get() = status in setOf(-1, 0, 401, 408, 429) || status >= 500
}

const val UNREACHABLE = "Can't reach the server."

/** What was typed, made into the server's address. Null when it can't be one. */
fun tidyAddress(typed: String): String? {
    var text = typed.trim().trimEnd('/')
    if (text.isEmpty() || text.any { it.isWhitespace() }) return null
    if (!text.contains("://")) text = "http://$text"
    text = text.removeSuffix("/mcp").removeSuffix("/app").trimEnd('/')
    return text.takeIf { it.toHttpUrlOrNull() != null }
}

/** On a private network: Tailscale, a home network, this machine, or a name only such a network knows. */
fun isPrivate(address: String): Boolean {
    val host = address.toHttpUrlOrNull()?.host ?: return false
    val n = host.split(".").mapNotNull { it.toIntOrNull() }
    if (n.size == 4 && host.count { it == '.' } == 3) {
        return n[0] == 10 || n[0] == 127 || n[0] == 192 && n[1] == 168 || n[0] == 172 && n[1] in 16..31 || n[0] == 100 && n[1] in 64..127
    }
    if (':' in host) return host == "::1" || host.startsWith("fd") || host.startsWith("fc") || host.startsWith("fe80")
    return '.' !in host || host.endsWith(".ts.net") || host.endsWith(".local")
}

/** PingBuddy's REST API (`/api/v1`). Every call reads the network on Dispatchers.IO. */
class Api(val base: String, private val token: String?) {
    // ---- account
    suspend fun health(): Health = get("/health")
    suspend fun authState(): AuthState = get("/auth/state")
    suspend fun login(email: String, password: String, device: String): Session =
        call("POST", "/auth/login", json { put("email", email); put("password", password); put("device", device) })
    suspend fun register(name: String, email: String, password: String): Session =
        call("POST", "/auth/register", json { put("email", email); put("password", password); put("name", name) })
    /** The session after single sign-on in the browser (see [Sso]). */
    suspend fun finish(code: String, verifier: String, device: String): Session =
        call("POST", "/auth/sso/finish", json { put("code", code); put("verifier", verifier); put("device", device) })
    suspend fun logout() { call<JsonObject>("POST", "/auth/logout", json {}) }
    suspend fun logoutAll() { call<JsonObject>("POST", "/auth/logout-all", json {}) }
    suspend fun me(): User = get<Me>("/auth/me").user ?: throw ApiError(-1, "That server answered with something this app can't read.")
    suspend fun meOrNull(): User? = get<Me>("/auth/me").user
    suspend fun rename(name: String) { call<JsonObject>("PATCH", "/auth/me", json { put("name", name) }) }
    suspend fun password(current: String, new: String) { call<JsonObject>("POST", "/auth/password", json { put("current", current); put("new", new) }) }
    suspend fun keys(): List<Key> = get<Keys>("/keys").keys
    suspend fun newKey(name: String, scope: String): NewKey = call("POST", "/keys", json { put("name", name); put("scope", scope) })
    suspend fun deleteKey(id: Int) { call<JsonObject>("DELETE", "/keys/$id") }

    // ---- reading
    suspend fun today(): Today = get("/today")
    suspend fun tasks(deleted: Boolean = false): List<Task> = get<Tasks>("/tasks" + if (deleted) "?deleted=1" else "").tasks
    suspend fun agents(): List<Agent> = get<Agents>("/agents").agents
    suspend fun run(id: Int): OneRun = get("/runs/$id")
    suspend fun events(run: Int, after: Int): Events = get("/runs/$run/events?after=$after")
    suspend fun runs(query: Map<String, Any?> = emptyMap()): Runs =
        get("/runs?" + query.entries.filter { it.value != null }.joinToString("&") { "${it.key}=${enc(it.value.toString())}" })

    // ---- tasks and agents, only with a connection
    suspend fun preview(s: Schedule): Preview = call("POST", "/schedule/preview", json { put("schedule", PbJson.encodeToJsonElement(s)); put("count", 5) })
    suspend fun parse(text: String): Parsed = call("POST", "/schedule/parse", json { put("text", text) })
    suspend fun createTask(body: JsonObject): Task = call("POST", "/tasks", body)
    suspend fun updateTask(id: Int, body: JsonObject): Task = call("PATCH", "/tasks/$id", body)
    suspend fun deleteTask(id: Int) { call<JsonObject>("DELETE", "/tasks/$id") }
    suspend fun restoreTask(id: Int): Task = call("POST", "/tasks/$id/restore", json {})
    suspend fun eventLink(id: Int, make: Boolean): Task = if (make) call("POST", "/tasks/$id/event-token", json {}) else call("DELETE", "/tasks/$id/event-token")
    suspend fun newConversation(agent: Int): Agent = call("POST", "/agents/$agent/new-session", json {})

    /** A write from the outbox. Gives the run it made, if it made one. */
    suspend fun send(method: String, path: String, body: JsonObject): Run? {
        val got: JsonObject = call(method, path, body)
        return if ("task_title" in got && "trigger" in got) runCatching { PbJson.decodeFromJsonElement<Run>(got) }.getOrNull() else null
    }

    /** Reads `/stream` until the connection ends or the caller is cancelled. After [onOpen] nothing is missed. */
    suspend fun stream(onOpen: () -> Unit, onEvent: (JsonObject) -> Unit) = withContext(Dispatchers.IO) {
        val call = live.newCall(request("GET", "/stream", null))
        // A blocked read only ends when the call is cancelled, so cancellation has to reach the call.
        val watch = launch(Dispatchers.Default) {
            try {
                awaitCancellation()
            } finally {
                call.cancel()
            }
        }
        try {
            call.execute().use { response ->
                if (!response.isSuccessful) throw ApiError(response.code, "No live updates.")
                val source = response.body?.source() ?: return@use
                onOpen()
                while (true) {
                    val line = source.readUtf8Line() ?: break
                    if (line.startsWith("data:")) runCatching { PbJson.decodeFromString<JsonObject>(line.removePrefix("data:")) }.getOrNull()?.let(onEvent)
                }
            }
        } catch (e: IOException) {
            ensureActive()
            throw e
        } finally {
            watch.cancel()
        }
    }

    // ---- plumbing
    private suspend inline fun <reified T> get(path: String): T = call("GET", path)

    private suspend inline fun <reified T> call(method: String, path: String, body: JsonElement? = null): T =
        decode(fetch(method, path, body?.toString()?.toRequestBody(JSON_TYPE)))

    private inline fun <reified T> decode(text: String): T = try {
        PbJson.decodeFromString<T>(text)
    } catch (_: SerializationException) {
        throw ApiError(-1, "That server answered with something this app can't read.")
    } catch (_: IllegalArgumentException) {
        throw ApiError(-1, "That server answered with something this app can't read.")
    }

    private fun request(method: String, path: String, body: RequestBody?): Request {
        val url = "$base/api/v1$path".toHttpUrlOrNull() ?: throw ApiError(0, "That isn't a server address.")
        return Request.Builder().url(url).method(method, body)
            .apply { if (token != null) header("Authorization", "Bearer $token") }
            .build()
    }

    private suspend fun fetch(method: String, path: String, body: RequestBody?): String = withContext(Dispatchers.IO) {
        val call = (if (method == "GET") plain else writes).newCall(request(method, path, body))
        val answer = suspendCancellableCoroutine { waiting ->
            waiting.invokeOnCancellation { call.cancel() }
            waiting.resume(runCatching { call.execute().use { it.code to (it.body?.string() ?: "") } })
        }
        val (code, text) = answer.getOrElse { throw ApiError(0, UNREACHABLE) }
        if (code !in 200..299) throw problem(code, text)
        text
    }

    companion object {
        private val JSON_TYPE = "application/json".toMediaType()
        private val plain = OkHttpClient.Builder().connectTimeout(6, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).callTimeout(40, TimeUnit.SECONDS).build()

        /**
         * For everything that changes something. OkHttp quietly sends a request again when a kept connection turns out
         * to be dead, and the server would start a second run. So: a new connection each time, and no second try here.
         */
        private val writes = plain.newBuilder().retryOnConnectionFailure(false).connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS)).build()

        /** The server sends a line every 20 s; silence for longer means the connection is gone. */
        private val live = plain.newBuilder().readTimeout(50, TimeUnit.SECONDS).callTimeout(0, TimeUnit.SECONDS).build()

        private fun enc(text: String): String = URLEncoder.encode(text, "UTF-8")
        fun json(body: JsonObjectBuilder.() -> Unit): JsonObject = buildJsonObject(body)

        fun problem(code: Int, body: String): ApiError {
            val p = runCatching { PbJson.decodeFromString<Problem>(body) }.getOrNull()
            return ApiError(code, p?.detail.string() ?: if (code >= 500) "Something went wrong on the server. Try again." else "The server answered $code.")
        }
    }
}
