package com.notreallyflash.pebble.ui.components

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.SelectableDates
import androidx.compose.material3.Text
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.format.Dates
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset

/**
 * A date shown in the shape of an input field; tapping it opens the date picker. Dates after
 * [latest] cannot be chosen. The server has the last word on the latest date it accepts.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DateField(
    label: String,
    date: LocalDate,
    latest: LocalDate,
    onDateChange: (LocalDate) -> Unit,
    modifier: Modifier = Modifier,
    helper: String? = null,
    error: String? = null,
    enabled: Boolean = true,
) {
    var picking by rememberSaveable { mutableStateOf(false) }
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
        Text(label, style = PebbleType.LabelMedium, color = PebbleColors.TextPrimary)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 52.dp)
                .clip(PebbleDimens.RadiusMd)
                .background(if (enabled) PebbleColors.SurfaceCard else PebbleColors.SurfaceDisabled)
                .border(
                    if (error != null) 2.dp else 1.dp,
                    if (error != null) PebbleColors.StatusDanger else PebbleColors.BorderInput,
                    PebbleDimens.RadiusMd,
                )
                .clickable(enabled = enabled, role = Role.Button, onClickLabel = "Change the date") { picking = true }
                .padding(horizontal = PebbleDimens.Space16),
            horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(painterResource(R.drawable.ic_calendar), contentDescription = null, tint = PebbleColors.IconDefault)
            Text(
                Dates.relative(date, latest),
                style = PebbleType.BodyMedium,
                color = if (enabled) PebbleColors.TextPrimary else PebbleColors.TextDisabled,
                modifier = Modifier.weight(1f),
            )
        }
        if (error != null) {
            FieldError(error)
        } else if (helper != null) {
            Text(helper, style = PebbleType.BodySmall, color = PebbleColors.TextSecondary)
        }
    }
    if (picking) {
        val lastMoment = latest.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli()
        val picker = rememberDatePickerState(
            initialSelectedDateMillis = date.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli(),
            selectableDates = object : SelectableDates {
                override fun isSelectableDate(utcTimeMillis: Long): Boolean = utcTimeMillis <= lastMoment

                override fun isSelectableYear(year: Int): Boolean = year <= latest.year
            },
        )
        DatePickerDialog(
            onDismissRequest = { picking = false },
            confirmButton = {
                PebbleButton(
                    label = "Choose",
                    onClick = {
                        picker.selectedDateMillis?.let {
                            onDateChange(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate())
                        }
                        picking = false
                    },
                    variant = ButtonVariant.Tertiary,
                )
            },
            dismissButton = {
                PebbleButton(label = "Cancel", onClick = { picking = false }, variant = ButtonVariant.Tertiary)
            },
        ) {
            DatePicker(state = picker)
        }
    }
}
