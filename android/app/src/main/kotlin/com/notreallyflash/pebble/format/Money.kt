package com.notreallyflash.pebble.format

import java.math.BigDecimal
import java.text.NumberFormat
import java.util.Currency
import java.util.Locale

/**
 * Amounts are [BigDecimal] from the API's decimal strings to the screen and back. Nothing
 * here rounds: an amount with more places than its currency is shown with all of them, and
 * an entry with too many places is refused, as the server refuses it.
 */
object Money {
    private const val MINUS = "\u2212"

    /** `€4,820.50` in the device's locale; a negative amount carries a real minus sign. */
    fun format(amount: BigDecimal, currencyCode: String, locale: Locale = Locale.getDefault()): String {
        val magnitude = magnitude(amount.abs(), currencyCode, locale)
        return if (amount.signum() < 0) MINUS + magnitude else magnitude
    }

    /** A transaction in a list: `+€3,200.00` for income, `−€42.80` for an expense. */
    fun signed(
        amount: BigDecimal,
        currencyCode: String,
        income: Boolean,
        locale: Locale = Locale.getDefault(),
    ): String = (if (income) "+" else MINUS) + magnitude(amount.abs(), currencyCode, locale)

    /** The symbol shown inside an amount field (`€`), or the code when there is none. */
    fun symbol(currencyCode: String, locale: Locale = Locale.getDefault()): String =
        currency(currencyCode)?.getSymbol(locale) ?: currencyCode

    /** How many decimal places the currency has (ISO 4217); two when the code is unknown. */
    fun decimalPlaces(currencyCode: String): Int =
        currency(currencyCode)?.defaultFractionDigits?.takeIf { it >= 0 } ?: 2

    /** The value as the user would type it: plain digits, no grouping, no exponent. */
    fun plain(amount: BigDecimal): String {
        val stripped = amount.stripTrailingZeros()
        return (if (stripped.scale() < 0) stripped.setScale(0) else stripped).toPlainString()
    }

    private fun magnitude(amount: BigDecimal, currencyCode: String, locale: Locale): String {
        val currency = currency(currencyCode)
        val places = maxOf(decimalPlaces(currencyCode), amount.stripTrailingZeros().scale())
        if (currency == null) {
            val number = NumberFormat.getNumberInstance(locale)
            number.minimumFractionDigits = places
            number.maximumFractionDigits = places
            return number.format(amount) + " " + currencyCode
        }
        val format = NumberFormat.getCurrencyInstance(locale)
        format.currency = currency
        format.minimumFractionDigits = places
        format.maximumFractionDigits = places
        return format.format(amount)
    }

    private fun currency(code: String): Currency? =
        try {
            Currency.getInstance(code)
        } catch (_: IllegalArgumentException) {
            null
        }
}

/** What the user typed into an amount field, checked before anything is sent. */
sealed interface AmountEntry {
    data class Valid(val amount: BigDecimal) : AmountEntry

    data object Empty : AmountEntry

    data object NotANumber : AmountEntry

    data object NotPositive : AmountEntry

    data class TooManyPlaces(val allowed: Int) : AmountEntry

    companion object {
        private val DIGITS = Regex("""-?\d{1,15}([.,]\d{1,8})?""")

        /**
         * Reads `42.80` or `42,80`. Grouping separators are not accepted, so `1,234` is one
         * and a bit, never a guess at one thousand. [signed] allows zero and negative values
         * (an opening balance); a transaction amount must be greater than zero.
         */
        fun parse(text: String, currencyCode: String, signed: Boolean = false): AmountEntry {
            val trimmed = text.trim()
            if (trimmed.isEmpty()) return Empty
            if (!DIGITS.matches(trimmed)) return NotANumber
            val amount = BigDecimal(trimmed.replace(',', '.'))
            if (!signed && amount.signum() <= 0) return NotPositive
            val allowed = Money.decimalPlaces(currencyCode)
            if (amount.stripTrailingZeros().scale() > allowed) return TooManyPlaces(allowed)
            return Valid(amount)
        }
    }
}
