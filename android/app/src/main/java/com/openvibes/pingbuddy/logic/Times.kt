package com.openvibes.pingbuddy.logic

import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.floor
import kotlin.math.roundToInt
import kotlin.math.roundToLong

/** Times as the web app says them, in the server's time zone: the one schedules are written in. */
class Times(val now: Instant, val zone: ZoneId) {
    private fun date(t: Instant): LocalDate = t.atZone(zone).toLocalDate()
    fun clock(t: Instant): String = CLOCK.format(t.atZone(zone))
    fun day(t: Instant): String = DAY.format(t.atZone(zone))

    /** "09:30", "Yesterday 09:30", "Tomorrow 09:30" or "Fri 18 Dec 09:30". */
    fun at(ts: String?): String {
        val t = instant(ts) ?: return ""
        return when (date(t)) {
            date(now) -> clock(t)
            date(now).minusDays(1) -> "Yesterday ${clock(t)}"
            date(now).plusDays(1) -> "Tomorrow ${clock(t)}"
            else -> "${day(t)} ${clock(t)}"
        }
    }

    fun until(ts: String?): String {
        val s = Duration.between(now, instant(ts) ?: return "").seconds
        return if (s < 30) "now" else "in " + span(s)
    }

    fun ago(ts: String?): String = instant(ts)?.let(::ago) ?: ""
    fun ago(t: Instant): String {
        val s = Duration.between(t, now).seconds
        return if (s < 45) "just now" else span(s) + " ago"
    }

    /** "in 12 min · 09:30", with the day when it isn't today. */
    fun next(ts: String?): String = "${until(ts)} · ${at(ts)}"

    fun since(ts: String?): Double? = instant(ts)?.let { Duration.between(it, now).toMillis().coerceAtLeast(0) / 1000.0 }

    companion object {
        private val CLOCK = DateTimeFormatter.ofPattern("HH:mm", Locale.UK)
        private val DAY = DateTimeFormatter.ofPattern("EEE d MMM", Locale.ENGLISH)

        fun instant(ts: String?): Instant? = ts?.let { runCatching { Instant.parse(it) }.getOrNull() }
        fun zone(tz: String): ZoneId = runCatching { ZoneId.of(tz) }.getOrDefault(ZoneId.of("UTC"))

        private fun span(seconds: Long): String {
            val m = (seconds / 60.0).roundToLong()
            if (m < 1) return "less than a minute"
            if (m < 60) return "$m min"
            val h = m / 60
            if (h < 24) return "$h h" + if (m % 60 > 0) " ${m % 60} min" else ""
            val d = (h / 24.0).roundToInt()
            return if (d == 1) "1 day" else "$d days"
        }

        fun duration(s: Double?): String {
            if (s == null) return ""
            if (s < 60) return "${s.roundToInt()} s"
            val m = floor(s / 60).toInt()
            return if (m < 60) "$m min ${(s % 60).toInt()} s" else "${m / 60} h ${m % 60} min"
        }
    }
}
