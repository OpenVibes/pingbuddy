package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import com.openvibes.pingbuddy.data.Copy
import com.openvibes.pingbuddy.data.Run
import com.openvibes.pingbuddy.data.What
import com.openvibes.pingbuddy.logic.Block
import com.openvibes.pingbuddy.logic.Choices
import com.openvibes.pingbuddy.logic.Mark as Ink
import com.openvibes.pingbuddy.logic.Markdown
import com.openvibes.pingbuddy.logic.Say
import com.openvibes.pingbuddy.logic.Span
import com.openvibes.pingbuddy.logic.Times
import com.openvibes.pingbuddy.logic.Tone

/** One run as a row that opens it. */
@Composable
fun RunLine(model: Model, c: Copy, t: Times, r: Run, task: Boolean = true) {
    val (word, tone) = Say.chip(r)
    Column(Modifier.fillMaxWidth().clickable(role = Role.Button) { model.open("run:${r.id}") }.padding(horizontal = 14.dp, vertical = 11.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (task) Say.title(r, c) else "Run #${r.number}", style = Type.strong, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f, fill = false))
            if (task) Text(" #${r.number}", style = Type.small, color = Skin.muted, maxLines = 1)
            Spacer(Modifier.weight(0.01f).widthIn(min = 8.dp))
            Chip(word, tone)
        }
        Text(Say.outcome(r), style = Type.small, color = Skin.text, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 3.dp))
        Hint(Say.meta(r, t), Modifier.padding(top = 2.dp))
    }
}

/** Rows with hairlines between them, in one panel. */
@Composable
fun <T> Rows(items: List<T>, row: @Composable (T) -> Unit) = Card {
    items.forEachIndexed { i, x -> if (i > 0) Line(); row(x) }
}

/** An open question with everything to answer it: the answers it offers, and a field. */
@Composable
fun AskCard(model: Model, c: Copy, t: Times, r: Run, open: Boolean = true) {
    val name = Say.title(r, c)
    Column(Modifier.fillMaxWidth().clip(Corner).background(Skin.askGround).border(1.dp, Skin.warnEdge, Corner).padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = 8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (open) name else "The agent asks", style = Type.strong)
                if (open) Hint("#${r.number} · ${t.ago(r.finishedAt ?: r.createdAt)}")
            }
            Chip("Needs you", Tone.Warn)
        }
        SelectionContainer { Text(r.question.ifEmpty { "The agent asked for your decision." }, style = Type.body, modifier = Modifier.padding(vertical = 10.dp)) }
        val answer = { text: String -> model.answer(r, name, text) }
        Choices.of(r.question).forEach { choice ->
            Btn(choice, { answer(choice) }, Modifier.fillMaxWidth())
        }
        Words(model, "reply:${r.id}", "Your answer", "Reply", answer)
        if (open) Btn("Open run", { model.open("run:${r.id}") }, look = Look.Quiet)
    }
}

/** A field that keeps its words, with one button that sends them. */
@Composable
fun Words(model: Model, key: String, label: String, button: String, onSend: (String) -> Unit) {
    val words = model.draft(key)
    Row(Modifier.fillMaxWidth().padding(vertical = 6.dp), verticalAlignment = Alignment.Bottom) {
        Field(words, { model.keepDraft(key, it) }, label, Modifier.weight(1f), hint = "$label…", showLabel = false, lines = 0)
        Btn(button, { onSend(words) }, Modifier.padding(start = 8.dp, bottom = 3.dp), Look.Primary, enabled = words.isNotBlank())
    }
}

/** What an agent wrote, with its headings, lists, code and links. */
@Composable
fun Written(text: String, modifier: Modifier = Modifier) {
    val blocks = remember(text) { Markdown.blocks(text) }
    SelectionContainer(modifier) { Blocks(blocks) }
}

@Composable
private fun Blocks(blocks: List<Block>) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        for (b in blocks) when (b) {
            is Block.Words -> Text(ink(b.text), style = Type.body)
            is Block.Title -> Text(ink(b.text), style = if (b.level <= 2) Type.heading else Type.strong, modifier = Modifier.padding(top = 4.dp).semantics { heading() })
            is Block.Code -> Mono(b.text)
            is Block.Points -> Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                b.items.forEachIndexed { i, item ->
                    Row {
                        Text(if (b.ordered) "${i + 1}." else "•", style = Type.body, color = Skin.muted, modifier = Modifier.widthIn(min = 20.dp).padding(end = 6.dp))
                        Text(ink(item), style = Type.body)
                    }
                }
            }
            is Block.Quote -> Box(Modifier.fillMaxWidth().clip(Corner).background(Skin.raised).padding(10.dp)) { Blocks(b.blocks) }
            is Block.Table -> Column(Modifier.horizontalScroll(rememberScrollState()).clip(Corner).border(1.dp, Skin.line, Corner)) {
                (listOf(b.head) + b.rows).forEachIndexed { n, row ->
                    if (n > 0) Box(Modifier.width((132 * b.head.size).dp).height(1.dp).background(Skin.line))
                    Row { row.forEach { Text(ink(it), style = if (n == 0) Type.label else Type.small, modifier = Modifier.width(132.dp).padding(8.dp)) } }
                }
            }
            Block.Rule -> Line()
        }
    }
}

/** Code and output: scrolls sideways instead of breaking its lines. */
@Composable
fun Mono(text: String, modifier: Modifier = Modifier, color: Color = Skin.text) = Box(modifier.fillMaxWidth().clip(Corner).background(Skin.ground).border(1.dp, Skin.line, Corner).horizontalScroll(rememberScrollState())) {
    Text(text, style = Type.mono, color = color, softWrap = false, modifier = Modifier.padding(10.dp))
}

private fun ink(spans: List<Span>): AnnotatedString = buildAnnotatedString {
    for (s in spans) {
        val style = when (s.mark) {
            Ink.Code -> SpanStyle(fontFamily = FontFamily.Monospace, background = Skin.raised)
            Ink.Strong -> SpanStyle(fontWeight = FontWeight.W700)
            Ink.Soft -> SpanStyle(fontStyle = FontStyle.Italic)
            Ink.None -> SpanStyle()
        }
        if (s.link != null) withLink(LinkAnnotation.Url(s.link, TextLinkStyles(SpanStyle(color = Skin.accent, textDecoration = TextDecoration.Underline)))) { append(s.text) }
        else withStyle(style) { append(s.text) }
    }
}
