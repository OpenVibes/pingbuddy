@file:OptIn(ExperimentalMaterial3Api::class)

package com.openvibes.pingbuddy.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDefaults
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.TimePicker
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset

@Composable
fun PickDate(start: LocalDate, close: () -> Unit, clear: (() -> Unit)? = null, onPick: (LocalDate) -> Unit) {
    val state = rememberDatePickerState(start.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli())
    val colors = DatePickerDefaults.colors(containerColor = Skin.panel)
    DatePickerDialog(
        close, colors = colors, shape = RoundedCornerShape(12.dp),
        confirmButton = { Btn("OK", { state.selectedDateMillis?.let { onPick(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate()) } }, look = Look.Primary) },
        dismissButton = {
            if (clear != null) Btn("Clear", clear, look = Look.Quiet)
            Btn("Cancel", close, look = Look.Quiet)
        },
    ) { DatePicker(state, colors = colors, title = null, headline = null, showModeToggle = false) }
}

@Composable
fun PickTime(start: LocalTime, close: () -> Unit, onPick: (LocalTime) -> Unit) {
    val state = rememberTimePickerState(start.hour, start.minute, is24Hour = true)
    Dialog(close) {
        Column(Modifier.clip(RoundedCornerShape(12.dp)).background(Skin.panel).verticalScroll(rememberScrollState()).padding(20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            TimePicker(state)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) {
                Btn("Cancel", close, look = Look.Quiet)
                Btn("OK", { onPick(LocalTime.of(state.hour, state.minute)) }, look = Look.Primary)
            }
        }
    }
}
