package com.openvibes.pingbuddy.logic

/** The web app's small Markdown (`md.js`): what agents write, as plain blocks. Nothing in it can become anything but text. */
sealed interface Block {
    data class Words(val text: List<Span>) : Block
    data class Title(val level: Int, val text: List<Span>) : Block
    data class Code(val text: String) : Block
    data class Points(val ordered: Boolean, val items: List<List<Span>>) : Block
    data class Quote(val blocks: List<Block>) : Block
    data class Table(val head: List<List<Span>>, val rows: List<List<List<Span>>>) : Block
    data object Rule : Block
}

enum class Mark { None, Code, Strong, Soft }

/** [link] is a web or mail address, and only that. */
data class Span(val text: String, val mark: Mark = Mark.None, val link: String? = null)

object Markdown {
    private val spans = Regex("""(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*|(?<!\w)_[^_\s][^_]*_(?!\w))|(\[[^\]]+\]\([^)\s]+\))|(https?://[^\s<>()]+[^\s<>().,;:!?'"])""")
    private val link = Regex("""^\[([^\]]+)\]\(([^)\s]+)\)$""")
    private val safe = Regex("""^(https?:|mailto:)""", RegexOption.IGNORE_CASE)
    private val fence = Regex("""^\s*(```|~~~)""")
    private val title = Regex("""^(#{1,6})\s+(.*)$""")
    private val rule = Regex("""^\s*([-*_])(\s*\1){2,}\s*$""")
    private val item = Regex("""^\s*([-*+]|\d+[.)])\s+""")
    private val tableLine = Regex("""^\s*\|?\s*:?-{2,}.*""")
    private val quote = Regex("""^\s*>\s?""")

    fun inline(text: String): List<Span> {
        val out = mutableListOf<Span>()
        var last = 0
        for (m in spans.findAll(text)) {
            if (m.range.first > last) out += Span(text.substring(last, m.range.first))
            val s = m.value
            when {
                m.groups[1] != null -> out += Span(s.drop(1).dropLast(1), Mark.Code)
                m.groups[2] != null -> out += Span(s.drop(2).dropLast(2), Mark.Strong)
                m.groups[3] != null -> out += Span(s.drop(1).dropLast(1), Mark.Soft)
                m.groups[4] != null -> link.find(s)!!.destructured.let { (label, url) -> out += Span(label, link = url.takeIf(safe::containsMatchIn)) }
                else -> out += Span(s, link = s)
            }
            last = m.range.last + 1
        }
        if (last < text.length) out += Span(text.substring(last))
        return out
    }

    private fun cells(line: String) = line.trim().removePrefix("|").removeSuffix("|").split("|").map { inline(it.trim()) }

    fun blocks(source: String): List<Block> {
        val lines = source.replace("\r\n", "\n").replace('\r', '\n').split("\n")
        val out = mutableListOf<Block>()
        var i = 0
        while (i < lines.size) {
            val line = lines[i]
            val open = fence.find(line)
            val head = title.find(line)
            when {
                line.isBlank() -> i++
                open != null -> {
                    val body = mutableListOf<String>()
                    i++
                    while (i < lines.size && !lines[i].trim().startsWith(open.groupValues[1])) body += lines[i++]
                    i++
                    out += Block.Code(body.joinToString("\n"))
                }
                head != null -> { out += Block.Title(head.groupValues[1].length, inline(head.groupValues[2])); i++ }
                rule.matches(line) -> { out += Block.Rule; i++ }
                line.trim().startsWith("|") && tableLine.matches(lines.getOrElse(i + 1) { "" }) -> {
                    val top = cells(line)
                    val rows = mutableListOf<List<List<Span>>>()
                    i += 2
                    while (i < lines.size && lines[i].trim().startsWith("|")) rows += cells(lines[i++])
                    out += Block.Table(top, rows)
                }
                quote.containsMatchIn(line) -> {
                    val body = mutableListOf<String>()
                    while (i < lines.size && quote.containsMatchIn(lines[i])) body += lines[i++].replaceFirst(quote, "")
                    out += Block.Quote(blocks(body.joinToString("\n")))
                }
                item.containsMatchIn(line) -> {
                    val items = mutableListOf<List<Span>>()
                    while (i < lines.size && (item.containsMatchIn(lines[i]) || lines[i].startsWith("  ") && lines[i].isNotBlank())) {
                        if (item.containsMatchIn(lines[i])) items += inline(lines[i].replaceFirst(item, ""))
                        else items[items.lastIndex] = items.last() + Span(" ") + inline(lines[i].trim())
                        i++
                    }
                    out += Block.Points(line.trimStart().first().isDigit(), items)
                }
                else -> {
                    val words = mutableListOf(line.trim())
                    i++
                    while (i < lines.size && lines[i].isNotBlank() && title.find(lines[i]) == null && fence.find(lines[i]) == null && !quote.containsMatchIn(lines[i]) && !item.containsMatchIn(lines[i])) words += lines[i++].trim()
                    out += Block.Words(inline(words.joinToString("\n")))
                }
            }
        }
        return out
    }
}
