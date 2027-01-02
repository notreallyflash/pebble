package com.notreallyflash.pebble.format

import java.time.LocalDate
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

class DatesTest {
    private val today = LocalDate.of(2027, 1, 5)

    @Test
    fun `recent days have names and other days are plain dates`() {
        assertEquals("Today", Dates.relative(today, today, Locale.UK))
        assertEquals("Yesterday", Dates.relative(today.minusDays(1), today, Locale.UK))
        assertEquals("Fri 1 Jan", Dates.relative(LocalDate.of(2027, 1, 1), today, Locale.UK))
        assertEquals("31 Dec 2026", Dates.relative(LocalDate.of(2026, 12, 31), today, Locale.UK))
    }

    @Test
    fun `a date is shown as the calendar date it is`() {
        assertEquals("1 Dec 2026", Dates.full(LocalDate.of(2026, 12, 1), Locale.UK))
        assertEquals("29 Feb 2028", Dates.full(LocalDate.of(2028, 2, 29), Locale.UK))
    }
}
