package com.notreallyflash.pebble.format

import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

object Dates {
    /** `Today`, `Yesterday`, `Tue 1 Dec`, or `1 Dec 2025` for another year. */
    fun relative(date: LocalDate, today: LocalDate, locale: Locale = Locale.getDefault()): String =
        when {
            date == today -> "Today"
            date == today.minusDays(1) -> "Yesterday"
            date.year == today.year -> DateTimeFormatter.ofPattern("EEE d MMM", locale).format(date)
            else -> full(date, locale)
        }

    /** `1 Dec 2026`. */
    fun full(date: LocalDate, locale: Locale = Locale.getDefault()): String =
        DateTimeFormatter.ofPattern("d MMM yyyy", locale).format(date)
}
