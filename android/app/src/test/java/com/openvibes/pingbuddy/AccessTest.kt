package com.openvibes.pingbuddy

import android.app.Application
import android.content.Intent
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import com.openvibes.pingbuddy.data.ApiError
import com.openvibes.pingbuddy.data.AuthState
import com.openvibes.pingbuddy.data.Me
import com.openvibes.pingbuddy.data.PbJson
import com.openvibes.pingbuddy.data.Rights
import com.openvibes.pingbuddy.data.Sso
import com.openvibes.pingbuddy.data.Store
import com.openvibes.pingbuddy.data.User
import com.openvibes.pingbuddy.ui.peoplePath
import com.openvibes.pingbuddy.ui.showSso
import com.openvibes.pingbuddy.ui.signInProblem
import com.openvibes.pingbuddy.ui.waitingText
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(application = TestApp::class, sdk = [35])
class AccessTest {
    private val app = ApplicationProvider.getApplicationContext<Application>() as TestApp

    @Test fun `user reads with and without the new fields`() {
        val oldOwner = PbJson.decodeFromString<User>("""{"id":1,"email":"o@example.com","role":"owner","created_at":"a"}""")
        assertNull(oldOwner.admin)
        assertNull(oldOwner.features)
        assertEquals("active", oldOwner.status)
        assertTrue(oldOwner.isAdmin && oldOwner.isOwner)
        assertTrue(oldOwner.may("see") && oldOwner.may("run") && oldOwner.may("agents"))

        val oldMember = PbJson.decodeFromString<User>("""{"id":2,"email":"m@example.com","role":"member","created_at":"b"}""")
        assertFalse(oldMember.isAdmin || oldMember.isOwner)
        assertTrue(oldMember.may("see") && oldMember.may("run") && oldMember.may("agents"))

        val limited = PbJson.decodeFromString<User>("""{"id":3,"email":"l@example.com","role":"member","admin":false,"status":"active","features":["see"]}""")
        assertFalse(limited.isAdmin)
        assertTrue(limited.may("see"))
        assertFalse(limited.may("run") || limited.may("agents"))

        val waiting = PbJson.decodeFromString<User>("""{"id":4,"email":"w@example.com","role":"member","admin":false,"status":"waiting","features":[]}""")
        assertTrue(waiting.rights().waiting)
        assertFalse(waiting.rights().canSee)

        val admin = PbJson.decodeFromString<User>("""{"id":5,"email":"a@example.com","role":"owner","admin":true,"status":"active","features":[]}""")
        assertTrue(admin.isAdmin && admin.rights().canSee && admin.rights().canRun && admin.rights().canAgents)

        assertNull(PbJson.decodeFromString<Me>("{}").user)
    }

    @Test fun `auth state reads sso present, null, or absent`() {
        assertNull(PbJson.decodeFromString<AuthState>("""{"needs_owner":false,"registration_open":true}""").sso)
        assertNull(PbJson.decodeFromString<AuthState>("""{"needs_owner":false,"sso":null}""").sso)
        val withSso = PbJson.decodeFromString<AuthState>("""{"needs_owner":false,"sso":{"name":"Family","start":"/api/v1/auth/sso/start"}}""")
        assertNotNull(withSso.sso)
        assertEquals("Family", withSso.sso?.name)
    }

    @Test fun `rights hide what a person may not use`() {
        val viewer = Rights(admin = false, features = setOf("see"), status = "active")
        assertTrue(viewer.canSee)
        assertFalse(viewer.canRun || viewer.canAgents || viewer.admin)

        val runner = Rights(admin = false, features = setOf("see", "run"), status = "active")
        assertTrue(runner.canSee && runner.canRun)
        assertFalse(runner.canAgents || runner.admin)

        val agentKeys = Rights(admin = false, features = setOf("see", "agents"), status = "active")
        assertTrue(agentKeys.canSee && agentKeys.canAgents)
        assertFalse(agentKeys.canRun || agentKeys.admin)

        val none = Rights(admin = false, features = emptySet(), status = "active")
        assertFalse(none.canSee || none.canRun || none.canAgents)
        assertTrue("nothing is switched on" in waitingText(none))

        val wait = Rights(admin = false, features = emptySet(), status = "waiting")
        assertFalse(wait.canSee)
        assertTrue("let you in" in waitingText(wait))

        val blocked = Rights(admin = false, features = setOf("see", "run", "agents"), status = "blocked")
        assertFalse(blocked.canSee || blocked.canRun || blocked.canAgents)
        assertTrue("blocked" in waitingText(blocked))

        val legacy = Rights(admin = false, features = null, status = "active")
        assertTrue(legacy.canSee && legacy.canRun && legacy.canAgents)
        assertFalse(legacy.admin)

        assertEquals("/app/#/settings/people", peoplePath(Rights(admin = true)))
        assertEquals("/app/#/settings/account", peoplePath(viewer))
    }

    @Test fun `sign-in flow decisions`() {
        assertTrue(showSso(null))
        assertTrue(showSso(true))
        assertFalse(showSso(false))

        assertTrue(signInProblem(null, "a@example.com", "secret1234", making = false).isNotEmpty())
        assertTrue(signInProblem("http://127.0.0.1:8750", "", "secret1234", making = false).isNotEmpty())
        assertTrue(signInProblem("http://127.0.0.1:8750", "a@example.com", "", making = false).isNotEmpty())
        assertEquals("", signInProblem("http://127.0.0.1:8750", "a@example.com", "short", making = false))
        assertTrue("10 characters" in signInProblem("http://127.0.0.1:8750", "a@example.com", "short", making = true))
        assertEquals("", signInProblem("http://127.0.0.1:8750", "a@example.com", "ten-charss", making = true))

        val forbidden = ApiError(403, "Your account waits for an admin to let you in.")
        assertTrue(forbidden.refused)
        assertFalse(forbidden.passing)
        assertFalse(forbidden.signedOut)
    }

    @Test fun `store upgrades cleanly and keeps rights across restarts`() {
        val prefs = app.getSharedPreferences("pingbuddy", 0)
        prefs.edit().clear()
            .putString("server", "http://127.0.0.1:8750")
            .putString("token", "locked")
            .putString("email", "old@example.com")
            .putString("owner", "1-old")
            .putBoolean("is_owner", true)
            .commit()
        val upgraded = Store(app, FakeLock)
        assertTrue(upgraded.isOwner && upgraded.isAdmin)
        assertNull(upgraded.features)
        assertTrue(upgraded.rights().canSee && upgraded.rights().canRun && upgraded.rights().canAgents)

        upgraded.remember("http://127.0.0.1:9000", "next@example.com")
        assertEquals("http://127.0.0.1:9000", upgraded.server)
        assertEquals("next@example.com", upgraded.email)

        upgraded.saveUser(User(2, "next@example.com", "Next", "member", admin = false, features = listOf("see"), status = "active"))
        val reloaded = Store(app, FakeLock)
        assertFalse(reloaded.isAdmin)
        assertEquals(setOf("see"), reloaded.features)
        assertTrue(reloaded.rights().canSee)
        assertFalse(reloaded.rights().canRun)

        reloaded.clearSession()
        assertFalse(prefs.contains("has_features") || prefs.contains("admin") || prefs.contains("status"))
    }

    @Test fun `sso answer matches only the right scheme, host and state once`() {
        val ssoPrefs = app.getSharedPreferences("sso", 0)
        ssoPrefs.edit().clear()
            .putString("server", "http://127.0.0.1:8750")
            .putString("verifier", "ver-1")
            .putString("state", "st-1")
            .putLong("at", System.currentTimeMillis())
            .commit()

        val httpIntent = Intent(Intent.ACTION_VIEW, Uri.parse("http://sso?code=c&state=st-1"))
        assertFalse(Sso.isAnswer(httpIntent))
        assertNull(Sso.answer(app, httpIntent))

        val wrongState = Intent(Intent.ACTION_VIEW, Uri.parse("com.openvibes.pingbuddy://sso?code=c&state=wrong"))
        assertTrue(Sso.isAnswer(wrongState))
        assertNull(Sso.answer(app, wrongState))

        val right = Intent(Intent.ACTION_VIEW, Uri.parse("com.openvibes.pingbuddy://sso?code=code-1&state=st-1"))
        val got = Sso.answer(app, right)
        assertEquals(Sso.Answer("http://127.0.0.1:8750", "code-1", "ver-1"), got)
        assertNull("used once", Sso.answer(app, right))
    }

    private object FakeLock : com.openvibes.pingbuddy.data.Lock {
        override fun lock(plain: String) = plain
        override fun unlock(stored: String) = stored
    }
}
