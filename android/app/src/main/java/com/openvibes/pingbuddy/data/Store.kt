package com.openvibes.pingbuddy.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Locks and unlocks the session token. */
interface Lock {
    fun lock(plain: String): String
    fun unlock(stored: String): String?
}

/** With a key that never leaves the Android Keystore. */
object KeystoreLock : Lock {
    private const val ALIAS = "pingbuddy-session"
    private const val TRANSFORM = "AES/GCM/NoPadding"

    private fun key(): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (keys.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val make = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        make.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return make.generateKey()
    }

    override fun lock(plain: String): String {
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        return Base64.encodeToString(cipher.iv + cipher.doFinal(plain.toByteArray()), Base64.NO_WRAP)
    }

    override fun unlock(stored: String): String? = runCatching {
        val raw = Base64.decode(stored, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(TRANSFORM)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
        String(cipher.doFinal(raw, 12, raw.size - 12))
    }.getOrNull()
}

/** What the phone remembers about itself and the session. */
class Store(context: Context, private val lock: Lock = KeystoreLock) {
    private val prefs = context.applicationContext.getSharedPreferences("pingbuddy", Context.MODE_PRIVATE)
    private var open: Api? = null

    val server: String get() = prefs.getString("server", "").orEmpty()
    val email: String get() = prefs.getString("email", "").orEmpty()
    val name: String get() = prefs.getString("name", "").orEmpty()

    /** Whose copy and outbox this is. Empty when signed out. */
    val owner: String get() = prefs.getString("owner", "").orEmpty()

    /** Only the account that owns the server (or an admin) may pause everything. */
    val isOwner: Boolean get() = prefs.getBoolean("is_owner", false)
    val isAdmin: Boolean get() = if (prefs.contains("admin")) prefs.getBoolean("admin", false) else isOwner
    val features: Set<String>? get() = if (prefs.getBoolean("has_features", false)) prefs.getStringSet("features", emptySet()).orEmpty() else null
    val status: String get() = prefs.getString("status", "active").orEmpty()
    fun rights(): Rights = Rights(isAdmin, features, status)

    /** The session ended on the server. What the phone keeps is still readable; what was done waits. */
    var expired: Boolean by flag("expired")
    var stayConnected: Boolean by flag("stay_connected")
    var askedNotifications: Boolean by flag("asked_notifications")

    /** Words not sent yet, by where they were typed. They outlive the app being killed, and signing in again. */
    fun draft(of: String): String = prefs.getString("draft:$of", "").orEmpty()
    fun keepDraft(of: String, words: String) = prefs.edit { if (words.isEmpty()) remove("draft:$of") else putString("draft:$of", words) }

    private fun flag(key: String) = object : kotlin.properties.ReadWriteProperty<Any?, Boolean> {
        override fun getValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>) = prefs.getBoolean(key, false)
        override fun setValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>, value: Boolean) = prefs.edit { putBoolean(key, value) }
    }

    @Synchronized
    fun api(): Api? {
        open?.let { return it }
        val secret = prefs.getString("token", null)?.let(lock::unlock)
        return (if (server.isBlank() || secret.isNullOrBlank()) null else Api(server, secret)).also { open = it }
    }

    /** The server and the email only, for the next try. */
    fun remember(base: String, who: String) = prefs.edit { putString("server", base); putString("email", who) }

    @Synchronized
    fun saveSession(base: String, token: String, user: User, owner: String) {
        open = null
        prefs.edit(commit = true) {
            putString("server", base)
            putString("token", lock.lock(token))
            putString("email", user.email)
            writeUser(user)
            putString("owner", owner)
            remove("expired")
        }
    }

    fun saveUser(user: User) = prefs.edit(commit = true) { writeUser(user) }

    private fun android.content.SharedPreferences.Editor.writeUser(user: User) {
        putString("name", user.name)
        putBoolean("is_owner", user.isOwner)
        if (user.admin != null) putBoolean("admin", user.admin) else remove("admin")
        if (user.features != null) {
            putBoolean("has_features", true)
            putStringSet("features", user.features.toSet())
        } else {
            remove("has_features")
            remove("features")
        }
        putString("status", user.status)
    }

    fun saveName(name: String) = prefs.edit { putString("name", name) }

    /** Keeps only the server and the email, to sign in again. */
    @Synchronized
    fun clearSession() {
        open = null
        prefs.edit(commit = true) {
            listOf("token", "owner", "is_owner", "admin", "has_features", "features", "status", "name", "stay_connected", "expired").forEach(::remove)
            prefs.all.keys.filter { it.startsWith("draft:") && it != "draft:$SHARED" }.forEach(::remove)
        }
    }

    companion object {
        /** Text shared into the app while nobody was signed in; it becomes a new task. */
        const val SHARED = "shared"
    }
}
