package com.notreallyflash.pebble.ui.wallets

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.Flash
import com.notreallyflash.pebble.api.models.WalletRequest
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.Outcome
import com.notreallyflash.pebble.format.AmountEntry
import java.time.LocalDate
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

enum class WalletField { NAME, BALANCE, DATE }

data class CreateWalletState(
    val name: String = "",
    val balance: String = "",
    val date: LocalDate,
    val saving: Boolean = false,
    val failure: String? = null,
    val fieldErrors: Map<WalletField, String> = emptyMap(),
    val created: Boolean = false,
)

/**
 * The form for a new wallet. Its request key is made when the form opens and is sent with
 * every attempt, so a retry after a lost answer finds the wallet the first attempt created
 * instead of making a second one.
 */
class CreateWalletViewModel(
    private val backend: Backend,
    private val spaceId: UUID,
    private val currency: String,
    private val flash: MutableStateFlow<Flash?>,
    today: LocalDate = LocalDate.now(),
    private val requestId: UUID = UUID.randomUUID(),
) : ViewModel() {
    private val current = MutableStateFlow(CreateWalletState(date = today))
    val state: StateFlow<CreateWalletState> = current.asStateFlow()

    fun name(value: String) = edit(WalletField.NAME) { it.copy(name = value) }

    fun balance(value: String) = edit(WalletField.BALANCE) { it.copy(balance = value) }

    fun date(value: LocalDate) = edit(WalletField.DATE) { it.copy(date = value) }

    /** What is wrong with the opening balance as typed, or `null`. Empty is not an error yet. */
    fun balanceError(form: CreateWalletState): String? =
        form.fieldErrors[WalletField.BALANCE] ?: when (val entry = AmountEntry.parse(form.balance, currency, signed = true)) {
            is AmountEntry.TooManyPlaces -> placesMessage(entry.allowed)
            AmountEntry.NotANumber -> "Enter a number, such as 250 or 250.50."
            else -> null
        }

    fun canSave(form: CreateWalletState): Boolean =
        form.name.isNotBlank() && !form.saving &&
            AmountEntry.parse(form.balance, currency, signed = true) is AmountEntry.Valid

    fun save() {
        val form = current.value
        val balance = AmountEntry.parse(form.balance, currency, signed = true) as? AmountEntry.Valid ?: return
        if (!canSave(form)) return
        val request = WalletRequest(
            clientRequestId = requestId,
            expectedPrimaryCurrency = currency,
            name = form.name.trim(),
            openingBalance = balance.amount,
            openingDate = form.date,
        )
        current.update { it.copy(saving = true, failure = null, fieldErrors = emptyMap()) }
        viewModelScope.launch {
            when (val answer = backend.createWallet(spaceId, request)) {
                is Outcome.Done -> {
                    flash.value = Flash("${answer.value.name} added.")
                    current.update { it.copy(saving = false, created = true) }
                }
                is Outcome.Refused -> current.update { refused(it, answer.problem) }
            }
        }
    }

    private fun refused(form: CreateWalletState, problem: ApiProblem): CreateWalletState {
        val fields = when (problem.slug) {
            "future-date" -> mapOf(WalletField.DATE to problem.message("Choose an earlier date."))
            "validation-error" -> problem.issues.mapNotNull { issue ->
                when (issue.field) {
                    "name" -> WalletField.NAME to issue.message
                    "opening_balance" -> WalletField.BALANCE to issue.message
                    "opening_date" -> WalletField.DATE to issue.message
                    else -> null
                }
            }.toMap()
            else -> emptyMap()
        }
        return form.copy(
            saving = false,
            fieldErrors = fields,
            failure = if (fields.isEmpty()) problem.message("The wallet was not added.") else null,
        )
    }

    private fun placesMessage(allowed: Int): String = when (allowed) {
        0 -> "$currency has no decimal places."
        1 -> "$currency has at most 1 decimal place."
        else -> "$currency has at most $allowed decimal places."
    }

    private fun edit(field: WalletField, change: (CreateWalletState) -> CreateWalletState) =
        current.update { change(it).copy(failure = null, fieldErrors = it.fieldErrors - field) }
}
