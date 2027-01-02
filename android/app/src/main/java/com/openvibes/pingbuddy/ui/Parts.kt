@file:OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)

package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.FlowRowScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import com.openvibes.pingbuddy.logic.Tone

enum class Look { Plain, Primary, Quiet, Danger }

val Corner = RoundedCornerShape(6.dp)

/** 48 dp to hit, 44 dp to see. */
@Composable
fun Btn(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, look: Look = Look.Plain, enabled: Boolean = true, icon: ImageVector? = null, after: ImageVector? = null) {
    val ink = when (look) { Look.Primary -> Skin.onAccent; Look.Danger -> Skin.bad; Look.Quiet -> Skin.muted; else -> Skin.text }
    Row(
        modifier.alpha(if (enabled) 1f else 0.5f).defaultMinSize(minHeight = 48.dp).clip(Corner).clickable(enabled = enabled, role = Role.Button, onClick = onClick).padding(vertical = 2.dp)
            .clip(Corner).background(when (look) { Look.Primary -> Skin.accent; Look.Quiet -> Color.Transparent; else -> Skin.raised })
            .then(if (look == Look.Plain || look == Look.Danger) Modifier.border(1.dp, Skin.edge, Corner) else Modifier)
            .defaultMinSize(minHeight = 44.dp).padding(horizontal = 14.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) { Icon(icon, null, Modifier.size(18.dp), tint = ink); Spacer(Modifier.width(8.dp)) }
        Text(text, style = Type.strong, color = ink, textAlign = TextAlign.Center)
        if (after != null) { Spacer(Modifier.width(8.dp)); Icon(after, null, Modifier.size(18.dp), tint = ink) }
    }
}

@Composable
fun IconBtn(icon: ImageVector, label: String, onClick: () -> Unit, modifier: Modifier = Modifier, tint: Color = Skin.muted, enabled: Boolean = true) {
    Box(
        modifier.size(48.dp).clip(CircleShape).clickable(enabled = enabled, onClickLabel = null, role = Role.Button, onClick = onClick).semantics { contentDescription = label }.alpha(if (enabled) 1f else 0.4f),
        contentAlignment = Alignment.Center,
    ) { Icon(icon, null, Modifier.size(21.dp), tint = tint) }
}

/** One of a few, side by side. */
@Composable
fun <T> Segmented(options: List<Pair<T, String>>, value: T, onPick: (T) -> Unit, modifier: Modifier = Modifier, fill: Boolean = false) {
    Row(modifier.clip(Corner).background(Skin.panel).border(1.dp, Skin.line, Corner)) {
        options.forEach { (id, label) ->
            val on = id == value
            Box(
                (if (fill) Modifier.weight(1f) else Modifier).selectable(on, role = Role.Tab) { onPick(id) }.defaultMinSize(minHeight = 48.dp).padding(3.dp).clip(RoundedCornerShape(4.dp))
                    .background(if (on) Skin.raised else Color.Transparent).defaultMinSize(minHeight = 42.dp).padding(horizontal = 10.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label, style = Type.label, color = if (on) Skin.text else Skin.muted, maxLines = 1) }
        }
    }
}

@Composable
fun Field(
    value: String, onChange: (String) -> Unit, label: String, modifier: Modifier = Modifier, hint: String? = null, password: Boolean = false, showLabel: Boolean = true,
    keyboard: KeyboardType = KeyboardType.Text, lines: Int = 1, style: TextStyle = Type.body, action: ImeAction = ImeAction.Default, leading: ImageVector? = null, onDone: (() -> Unit)? = null,
) {
    var hidden by remember(password) { mutableStateOf(password) }
    Column(modifier.fillMaxWidth()) {
        if (showLabel) Text(label, style = Type.small, color = Skin.muted, modifier = Modifier.padding(bottom = 5.dp).clearAndSetSemantics {})
        OutlinedTextField(
            value = value, onValueChange = onChange, modifier = Modifier.fillMaxWidth().semantics { contentDescription = label },
            singleLine = lines == 1, minLines = lines.coerceAtLeast(1), maxLines = if (lines == 1) 1 else 8, textStyle = style, shape = Corner,
            leadingIcon = leading?.let { { Icon(it, null, Modifier.size(20.dp), tint = Skin.muted) } },
            trailingIcon = if (password) { { IconBtn(if (hidden) Icons.Eye else Icons.EyeOff, if (hidden) "Show password" else "Hide password", { hidden = !hidden }) } } else null,
            placeholder = hint?.let { { Text(it, style = Type.body, color = Skin.muted, maxLines = if (lines == 1) 1 else 3, overflow = TextOverflow.Ellipsis) } },
            visualTransformation = if (password && hidden) PasswordVisualTransformation() else VisualTransformation.None,
            keyboardOptions = KeyboardOptions(
                keyboardType = if (password) KeyboardType.Password else keyboard, imeAction = action,
                capitalization = if (keyboard == KeyboardType.Text && !password) KeyboardCapitalization.Sentences else KeyboardCapitalization.None,
            ),
            keyboardActions = KeyboardActions(onAny = { onDone?.invoke() ?: defaultKeyboardAction(action) }),
            colors = OutlinedTextFieldDefaults.colors(
                unfocusedBorderColor = Skin.line, focusedBorderColor = Skin.accent, cursorColor = Skin.accent, unfocusedContainerColor = Skin.panel, focusedContainerColor = Skin.panel,
            ),
        )
    }
}

/** A flat panel with a hairline. */
@Composable
fun Card(modifier: Modifier = Modifier, line: Color = Skin.line, onClick: (() -> Unit)? = null, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier.fillMaxWidth().clip(Corner).background(Skin.panel).border(BorderStroke(1.dp, line), Corner).then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier),
        content = content,
    )
}

@Composable
fun Heading(text: String, modifier: Modifier = Modifier, color: Color = Skin.muted, style: TextStyle = Type.strong) =
    Text(text, style = style, color = color, modifier = modifier.semantics { heading() })

@Composable
fun Hint(text: String, modifier: Modifier = Modifier, color: Color = Skin.muted) = Text(text, style = Type.small, color = color, modifier = modifier)

@Composable
fun Line(modifier: Modifier = Modifier) = Box(modifier.fillMaxWidth().height(1.dp).background(Skin.line))

/** A state in one word, in its colour. */
@Composable
fun Chip(text: String, tone: Tone = Tone.Plain) {
    val (ink, ground, edge) = when (tone) {
        Tone.Ok -> Triple(Skin.ok, Skin.okGround, Skin.okEdge)
        Tone.Bad -> Triple(Skin.bad, Skin.badGround, Skin.badEdge)
        Tone.Warn -> Triple(Skin.warn, Skin.warnGround, Skin.warnEdge)
        Tone.Live -> Triple(Skin.accent, Skin.liveGround, Skin.liveEdge)
        Tone.Plain -> Triple(Skin.muted, Skin.raised, Skin.edge)
    }
    Text(text, style = Type.tiny, color = ink, maxLines = 1, modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(ground).border(1.dp, edge, RoundedCornerShape(4.dp)).padding(horizontal = 8.dp, vertical = 3.dp))
}

@Composable
fun Section(title: String, count: String = "", modifier: Modifier = Modifier, trailing: @Composable RowScope.() -> Unit = {}) {
    Row(modifier.fillMaxWidth().padding(top = 14.dp).defaultMinSize(minHeight = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        Heading(title, style = Type.label)
        if (count.isNotEmpty()) Text(count, style = Type.tiny, color = Skin.muted, modifier = Modifier.padding(start = 8.dp).border(1.dp, Skin.edge, CircleShape).padding(horizontal = 8.dp, vertical = 2.dp))
        Spacer(Modifier.weight(1f))
        trailing()
    }
}

@Composable
fun Wrap(modifier: Modifier = Modifier, gap: Dp = 8.dp, content: @Composable FlowRowScope.() -> Unit) =
    FlowRow(modifier, horizontalArrangement = Arrangement.spacedBy(gap), verticalArrangement = Arrangement.spacedBy(gap / 2), itemVerticalAlignment = Alignment.CenterVertically, content = content)

/** The top of a page that was opened from somewhere. */
@Composable
fun Header(title: String, back: () -> Unit, trailing: @Composable RowScope.() -> Unit = {}) {
    Row(Modifier.fillMaxWidth().padding(horizontal = 4.dp).defaultMinSize(minHeight = 56.dp), verticalAlignment = Alignment.CenterVertically) {
        IconBtn(Icons.Left, "Back", back)
        Text(title, style = Type.heading, modifier = Modifier.weight(1f).padding(horizontal = 4.dp).semantics { heading() }, maxLines = 2, overflow = TextOverflow.Ellipsis)
        trailing()
    }
    Line()
}

@Composable
fun Toggle(title: String, detail: String?, on: Boolean, modifier: Modifier = Modifier, enabled: Boolean = true, inset: Dp = 14.dp, onChange: (Boolean) -> Unit) {
    Row(
        modifier.fillMaxWidth().toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onChange).defaultMinSize(minHeight = 56.dp).padding(horizontal = inset, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f).padding(end = 14.dp)) {
            Text(title, style = Type.body)
            if (detail != null) Hint(detail)
        }
        Switch(on, null, enabled = enabled, colors = SwitchDefaults.colors(
            checkedTrackColor = Skin.accent, checkedThumbColor = Skin.onAccent, uncheckedTrackColor = Skin.raised, uncheckedThumbColor = Skin.muted, uncheckedBorderColor = Skin.muted,
        ))
    }
}

/** Choices that wrap; the picked one has the accent's edge. */
@Composable
fun <T> Pills(options: List<Pair<T, String>>, value: T?, onPick: (T) -> Unit) = Wrap {
    options.forEach { (id, label) ->
        val on = id == value
        Box(
            Modifier.clip(Corner).selectable(on, role = Role.RadioButton) { onPick(id) }.defaultMinSize(minHeight = 48.dp).padding(vertical = 3.dp).clip(Corner)
                .background(if (on) Skin.raised else Skin.panel).border(if (on) 1.5.dp else 1.dp, if (on) Skin.accent else Skin.line, Corner).defaultMinSize(minHeight = 42.dp).padding(horizontal = 13.dp),
            contentAlignment = Alignment.Center,
        ) { Text(label, style = Type.label, color = if (on) Skin.text else Skin.muted) }
    }
}

/** A sheet at the bottom, over the screen. Back and a tap beside it close it. */
@Composable
fun Sheet(title: String, close: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    Dialog(close, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        (LocalView.current.parent as? DialogWindowProvider)?.window?.setDimAmount(0.5f)
        Column(Modifier.fillMaxWidth().statusBarsPadding().padding(top = 24.dp), verticalArrangement = Arrangement.Bottom) {
            // Not a button to a screen reader: that has "Close" and the back gesture.
            Box(Modifier.fillMaxWidth().weight(1f).pointerInput(Unit) { detectTapGestures { close() } })
            SheetBody(title, close, content)
        }
    }
}

@Composable
private fun SheetBody(title: String, close: () -> Unit, content: @Composable ColumnScope.() -> Unit) {
    CompositionLocalProvider(androidx.compose.material3.LocalContentColor provides Skin.text) {
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp)).background(Skin.ground).navigationBarsPadding().imePadding()) {
            Row(Modifier.padding(start = 16.dp, end = 4.dp, top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(title, style = Type.heading, modifier = Modifier.weight(1f).semantics { heading() })
                IconBtn(Icons.Close, "Close", close)
            }
            Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 16.dp), content = content)
        }
    }
}

/** The buttons that end a sheet, the main one last. */
@Composable
fun SheetEnd(main: String, onMain: () -> Unit, other: String = "Cancel", onOther: () -> Unit, enabled: Boolean = true) {
    Row(Modifier.fillMaxWidth().padding(top = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) {
        Btn(other, onOther, look = Look.Quiet)
        Btn(main, onMain, look = Look.Primary, enabled = enabled)
    }
}
