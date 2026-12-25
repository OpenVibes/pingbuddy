package com.openvibes.pingbuddy.logic

/**
 * The answers a question itself offers, for one-tap buttons. The server sends only the question's words, so this reads
 * them, and rather finds nothing than something wrong: a wrong button would answer the agent with what nobody meant.
 */
object Choices {
    private const val MOST = 6
    private const val LONGEST = 80
    private val numbered = Regex("""^\s*(?:[❯>*›]\s*)?(\d{1,2})[.)]\s+(\S.*?)\s*$""")
    private val yesNo = Regex("""[(\[]\s*y(?:es)?\s*/\s*n(?:o)?\s*[)\]]|\byes or no\b""", RegexOption.IGNORE_CASE)
    private const val ASKS = """(?:(?:shall|should|may|can|could) (?:i|we)|(?:do|would) you (?:want|like) me to)"""
    private val either = Regex("""^$ASKS (.+?),? or (?:(?:shall|should) (?:i|we) |rather )?([^,]+)\?$""", RegexOption.IGNORE_CASE)
    private val closed = Regex("""^(?:$ASKS .+|(?:is|are) (?:it|this|that|these|they) (?:ok|okay|fine|right|correct|safe)\b.*)\?$""", RegexOption.IGNORE_CASE)
    private val clause = Regex("""^(?:is|are|do|does|did|it|you|that|this|would|will|can|could|what|which|something|anything)\b.*""", RegexOption.IGNORE_CASE)

    fun of(question: String): List<String> {
        val q = question.trim()
        if (q.isEmpty()) return emptyList()
        list(q)?.let { return it }
        if (yesNo.containsMatchIn(q)) return listOf("Yes", "No")
        // Only one question, and it is the last sentence: with two, nobody could tell which one "Yes" answers.
        if (q.count { it == '?' } != 1 || !q.endsWith("?")) return emptyList()
        val last = q.split(Regex("""(?<=[.!:])\s+|\n+""")).last().trim()
        either.find(last)?.let { m ->
            val parts = m.groupValues.drop(1).map { it.trim().trimEnd(',').replaceFirstChar(Char::uppercase) }
            if (parts[1].equals("not", ignoreCase = true)) return listOf("Yes", "No")
            return if (!clause.matches(parts[1]) && parts.all { it.length in 2..LONGEST } && parts.none { Regex("""\bor\b|,""").containsMatchIn(it) }) parts else emptyList()
        }
        return if (closed.matches(last) && !Regex("""\bor\b""").containsMatchIn(last)) listOf("Yes", "No") else emptyList()
    }

    /** "1. Yes  2. No" as the CLIs draw it: the numbers must count up from 1, and nothing else may be numbered. */
    private fun list(q: String): List<String>? {
        val found = q.lines().mapNotNull { numbered.find(it) }
        if (found.size !in 2..MOST || found.withIndex().any { (i, m) -> m.groupValues[1] != "${i + 1}" }) return null
        return found.map { "${it.groupValues[1]}. ${it.groupValues[2]}" }.takeIf { all -> all.all { it.length <= LONGEST } }
    }

    /** What fits on a button of a notification; the whole answer is sent. */
    fun label(choice: String, room: Int = 26): String {
        if (choice.length <= room) return choice
        val cut = choice.take(room - 1)
        return cut.substringBeforeLast(' ', cut).trimEnd(',', ' ') + "…"
    }
}
