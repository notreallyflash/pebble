package com.notreallyflash.pebble.format

import java.math.BigDecimal
import java.time.LocalDate
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Test

class MoneyTest {
    private val us = Locale.US

    @Test
    fun `an amount is shown with its currency's places and nothing is rounded away`() {
        assertEquals("€4,820.50", Money.format(BigDecimal("4820.5000"), "EUR", us))
        assertEquals("€0.00", Money.format(BigDecimal.ZERO, "EUR", us))
        assertEquals("€1.005", Money.format(BigDecimal("1.005"), "EUR", us))
    }

    @Test
    fun `a negative balance carries a real minus sign`() {
        assertEquals("\u2212€12.30", Money.format(BigDecimal("-12.30"), "EUR", us))
    }

    @Test
    fun `income and expense differ by sign, not only by colour`() {
        assertEquals("+€3,200.00", Money.signed(BigDecimal("3200"), "EUR", income = true, locale = us))
        assertEquals("\u2212€42.80", Money.signed(BigDecimal("42.80"), "EUR", income = false, locale = us))
    }

    @Test
    fun `the decimal places follow the currency`() {
        assertEquals(0, Money.decimalPlaces("JPY"))
        assertEquals(2, Money.decimalPlaces("EUR"))
        assertEquals(3, Money.decimalPlaces("KWD"))
    }

    @Test
    fun `an entry is read with a point or a comma and never with grouping`() {
        assertEquals(AmountEntry.Valid(BigDecimal("42.80")), AmountEntry.parse("42.80", "EUR"))
        assertEquals(AmountEntry.Valid(BigDecimal("42.8")), AmountEntry.parse(" 42,8 ", "EUR"))
        assertEquals(AmountEntry.NotANumber, AmountEntry.parse("1,234.50", "EUR"))
        assertEquals(AmountEntry.NotANumber, AmountEntry.parse("abc", "EUR"))
        assertEquals(AmountEntry.Empty, AmountEntry.parse("  ", "EUR"))
    }

    @Test
    fun `a transaction amount must be greater than zero`() {
        assertEquals(AmountEntry.NotPositive, AmountEntry.parse("0", "EUR"))
        assertEquals(AmountEntry.NotPositive, AmountEntry.parse("0.00", "EUR"))
        assertEquals(AmountEntry.NotPositive, AmountEntry.parse("-5", "EUR"))
    }

    @Test
    fun `an opening balance may be zero or negative`() {
        assertEquals(AmountEntry.Valid(BigDecimal("0")), AmountEntry.parse("0", "EUR", signed = true))
        assertEquals(AmountEntry.Valid(BigDecimal("-25.50")), AmountEntry.parse("-25.50", "EUR", signed = true))
    }

    @Test
    fun `more places than the currency has are refused, not rounded`() {
        assertEquals(AmountEntry.TooManyPlaces(2), AmountEntry.parse("1.005", "EUR"))
        assertEquals(AmountEntry.TooManyPlaces(0), AmountEntry.parse("100.5", "JPY"))
        assertEquals(AmountEntry.Valid(BigDecimal("1.250")), AmountEntry.parse("1.250", "EUR"))
        assertEquals(AmountEntry.Valid(BigDecimal("1.005")), AmountEntry.parse("1.005", "KWD"))
    }

    @Test
    fun `dates near today are named`() {
        val today = LocalDate.of(2026, 12, 3)
        assertEquals("Today", Dates.relative(today, today, us))
        assertEquals("Yesterday", Dates.relative(today.minusDays(1), today, us))
        assertEquals("Tue 1 Dec", Dates.relative(LocalDate.of(2026, 12, 1), today, us))
        assertEquals("30 Dec 2025", Dates.relative(LocalDate.of(2025, 12, 30), today, us))
    }
}
