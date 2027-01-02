package com.notreallyflash.pebble.ui.setup

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.Outcome
import java.util.Currency
import java.util.Locale
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class SetupState(
    val currency: String = "",
    val working: Boolean = false,
    val failure: String? = null,
    val opened: Boolean = false,
) {
    val canSubmit: Boolean get() = currency.length == 3 && !working
}

/** Opens the personal space in the currency the user chooses. */
class SetupViewModel(private val backend: Backend, locale: Locale = Locale.getDefault()) : ViewModel() {
    private val current = MutableStateFlow(SetupState(currency = localCurrency(locale)))
    val state: StateFlow<SetupState> = current.asStateFlow()

    /** Three letters, upper case: an ISO 4217 code. Whether it is supported is the server's call. */
    fun currency(value: String) = current.update {
        it.copy(currency = value.filter(Char::isLetter).take(3).uppercase(Locale.ROOT), failure = null)
    }

    /** The screen has acted on [SetupState.opened]. */
    fun handled() = current.update { it.copy(opened = false) }

    fun submit() {
        val form = current.value
        if (!form.canSubmit) return
        current.update { it.copy(working = true, failure = null) }
        viewModelScope.launch {
            when (val answer = backend.openPersonalSpace(form.currency)) {
                is Outcome.Done -> current.update { it.copy(working = false, opened = true) }
                is Outcome.Refused -> current.update {
                    val problem = answer.problem
                    val message = problem.issues.firstOrNull()?.message
                        ?.let { "Pebble does not support ${form.currency}. Enter another currency code." }
                        ?: problem.message("Could not set up your space.")
                    it.copy(working = false, failure = message)
                }
            }
        }
    }

    private companion object {
        /** The currency of the device's region, as a suggestion the user can change. */
        fun localCurrency(locale: Locale): String =
            try {
                Currency.getInstance(locale)?.currencyCode.orEmpty()
            } catch (_: IllegalArgumentException) {
                ""
            }
    }
}
