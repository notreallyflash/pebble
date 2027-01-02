package com.notreallyflash.pebble.ui.entry

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.Flash
import com.notreallyflash.pebble.api.models.CategoryView
import com.notreallyflash.pebble.api.models.TransactionCreated
import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.api.models.WalletView
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.DeviceStore
import com.notreallyflash.pebble.data.EntryDraft
import com.notreallyflash.pebble.data.Outcome
import com.notreallyflash.pebble.format.AmountEntry
import com.notreallyflash.pebble.format.Money
import java.time.LocalDate
import java.time.format.DateTimeParseException
import java.util.UUID
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class EntryField { AMOUNT, CATEGORY, WALLET, DATE, NOTE }

data class EntryState(
    val loading: Boolean = true,
    val loadProblem: ApiProblem? = null,
    val income: Boolean = false,
    val amount: String = "",
    val expenseCategories: List<CategoryView> = emptyList(),
    val incomeCategories: List<CategoryView> = emptyList(),
    val categoryId: UUID? = null,
    val wallets: List<WalletView> = emptyList(),
    val walletId: UUID? = null,
    val date: LocalDate,
    val note: String = "",
    val saving: Boolean = false,
    /** The form was filled from an entry that an earlier attempt did not finish saving. */
    val restored: Boolean = false,
    val failure: String? = null,
    val fieldErrors: Map<EntryField, String> = emptyMap(),
    val saved: Boolean = false,
) {
    /** The categories of the chosen type, in the server's order: recently used first. */
    val categories: List<CategoryView> get() = if (income) incomeCategories else expenseCategories
}

/**
 * Quick entry of one income or expense (flow F2).
 *
 * The request key is made when the form opens and is reused for every attempt to save it.
 * Before a request leaves, the entry and its key are written to the device; they are removed
 * only when the server has answered. If the answer is lost, or the app is closed first, the
 * form comes back with the same key, and saving it again returns the first result instead of
 * recording the money twice.
 */
class EntryViewModel(
    private val backend: Backend,
    private val device: DeviceStore,
    private val spaceId: UUID,
    private val currency: String,
    private val flash: MutableStateFlow<Flash?>,
    private val today: LocalDate = LocalDate.now(),
    private val newRequestId: () -> UUID = UUID::randomUUID,
    private val io: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private var requestId: UUID = newRequestId()
    private val current = MutableStateFlow(EntryState(date = today))
    val state: StateFlow<EntryState> = current.asStateFlow()

    init {
        load()
    }

    /** Read the wallets and categories, and bring back an unsaved entry if there is one. */
    fun load() {
        current.update { it.copy(loading = true, loadProblem = null) }
        viewModelScope.launch {
            val walletsCall = async { backend.wallets(spaceId) }
            val categoriesCall = async { backend.categories(spaceId) }
            val walletsAnswer = walletsCall.await()
            val categoriesAnswer = categoriesCall.await()
            val problem = (walletsAnswer as? Outcome.Refused)?.problem
                ?: (categoriesAnswer as? Outcome.Refused)?.problem
            if (walletsAnswer !is Outcome.Done || categoriesAnswer !is Outcome.Done) {
                current.update { it.copy(loading = false, loadProblem = problem) }
                return@launch
            }
            val draft = withContext(io) { device.draft(spaceId) }
            val remembered = withContext(io) { device.lastWallet(spaceId) }
            current.update { before ->
                val form = if (draft != null && !before.restored) restore(before, draft) else before
                val wallets = walletsAnswer.value.wallets.filter { !it.archived }
                val categories = categoriesAnswer.value
                val known = (if (form.income) categories.income else categories.expense).map { it.id }
                form.copy(
                    loading = false,
                    wallets = wallets,
                    expenseCategories = categories.expense.filter { !it.archived },
                    incomeCategories = categories.income.filter { !it.archived },
                    categoryId = form.categoryId?.takeIf { it in known },
                    walletId = defaultWallet(form.walletId, wallets, remembered),
                )
            }
        }
    }

    fun income(value: Boolean) = current.update {
        if (it.income == value) it else it.copy(income = value, categoryId = null, fieldErrors = it.fieldErrors - EntryField.CATEGORY, failure = null)
    }

    fun amount(value: String) = edit(EntryField.AMOUNT) { it.copy(amount = value) }

    fun category(id: UUID) = edit(EntryField.CATEGORY) { it.copy(categoryId = id) }

    fun wallet(id: UUID) = edit(EntryField.WALLET) { it.copy(walletId = id) }

    fun date(value: LocalDate) = edit(EntryField.DATE) { it.copy(date = value) }

    fun note(value: String) = edit(EntryField.NOTE) { it.copy(note = value.take(MAX_NOTE)) }

    /** What is wrong with the amount as typed, or `null`. An empty field is not an error yet. */
    fun amountError(form: EntryState): String? =
        form.fieldErrors[EntryField.AMOUNT] ?: when (val entry = AmountEntry.parse(form.amount, currency)) {
            AmountEntry.NotPositive, AmountEntry.NotANumber -> "Enter an amount greater than 0."
            is AmountEntry.TooManyPlaces -> when (entry.allowed) {
                0 -> "$currency has no decimal places."
                1 -> "$currency has at most 1 decimal place."
                else -> "$currency has at most ${entry.allowed} decimal places."
            }
            else -> null
        }

    /** Save stays off until the amount, the category and the wallet are all valid (UX-3). */
    fun canSave(form: EntryState): Boolean =
        !form.loading && !form.saving &&
            AmountEntry.parse(form.amount, currency) is AmountEntry.Valid &&
            form.categories.any { it.id == form.categoryId } &&
            form.wallets.any { it.id == form.walletId }

    fun save() {
        val form = current.value
        if (!canSave(form)) return
        val amount = (AmountEntry.parse(form.amount, currency) as AmountEntry.Valid).amount
        val categoryId = form.categoryId ?: return
        val walletId = form.walletId ?: return
        val request = TransactionRequest(
            amount = amount,
            categoryId = categoryId,
            clientRequestId = requestId,
            expectedPrimaryCurrency = currency,
            occurredOn = form.date,
            type = if (form.income) TransactionRequest.Type.INCOME else TransactionRequest.Type.EXPENSE,
            walletId = walletId,
            note = form.note.trim().ifEmpty { null },
        )
        current.update { it.copy(saving = true, failure = null, fieldErrors = emptyMap()) }
        viewModelScope.launch {
            withContext(io) { device.saveDraft(spaceId, draftOf(form)) }
            when (val answer = backend.createTransaction(spaceId, request)) {
                is Outcome.Done -> {
                    withContext(io) {
                        device.clearDraft(spaceId)
                        device.rememberWallet(spaceId, walletId)
                    }
                    flash.value = saved(form, answer.value)
                    current.update { it.copy(saving = false, saved = true) }
                }
                is Outcome.Refused -> refused(answer.problem)
            }
        }
    }

    private suspend fun refused(problem: ApiProblem) {
        if (problem.outcomeUnknown) {
            // The entry may or may not be recorded. It stays on the device with its key, and
            // Save sends the very same request again.
            current.update {
                it.copy(saving = false, failure = "Not saved yet. " + problem.message("Try again."))
            }
            return
        }
        if (problem.kind == ApiProblem.Kind.SIGNED_OUT) {
            // Nothing was written, and the app is about to ask the user to sign in. The entry
            // stays on the device and comes back, under the same key, when they return.
            current.update { it.copy(saving = false, failure = "Sign in again to save this entry.") }
            return
        }
        // The server answered and wrote nothing: the entry no longer needs to survive a restart.
        withContext(io) { device.clearDraft(spaceId) }
        val detail = problem.message("This entry was not saved.")
        when (problem.slug) {
            "idempotency-key-reuse" -> {
                // An entry was already saved under this key with other details. The user
                // reviews it; saving again from here is a new entry, under a new key.
                requestId = newRequestId()
                current.update {
                    it.copy(
                        saving = false,
                        failure = "This entry was already saved differently. Check your recent activity before saving it again.",
                    )
                }
            }
            "category-archived", "unknown-category", "category-type-mismatch" -> {
                fieldError(EntryField.CATEGORY, detail) { it.copy(categoryId = null) }
                load()
            }
            "unknown-wallet" -> {
                fieldError(EntryField.WALLET, detail) { it.copy(walletId = null) }
                load()
            }
            "future-date", "before-opening-date" -> fieldError(EntryField.DATE, detail)
            "validation-error" -> {
                val fields = problem.issues.mapNotNull { issue ->
                    when (issue.field) {
                        "amount" -> EntryField.AMOUNT
                        "category_id" -> EntryField.CATEGORY
                        "wallet_id" -> EntryField.WALLET
                        "occurred_on" -> EntryField.DATE
                        "note" -> EntryField.NOTE
                        else -> null
                    }?.let { it to issue.message }
                }.toMap()
                current.update {
                    it.copy(saving = false, fieldErrors = fields, failure = if (fields.isEmpty()) detail else null)
                }
            }
            else -> current.update { it.copy(saving = false, failure = detail) }
        }
    }

    private fun fieldError(field: EntryField, message: String, change: (EntryState) -> EntryState = { it }) =
        current.update { change(it).copy(saving = false, fieldErrors = mapOf(field to message)) }

    private fun edit(field: EntryField, change: (EntryState) -> EntryState) =
        current.update { change(it).copy(failure = null, fieldErrors = it.fieldErrors - field) }

    private fun saved(form: EntryState, result: TransactionCreated): Flash {
        val wallet = form.wallets.firstOrNull { it.id == form.walletId }?.name ?: "The wallet"
        val balance = Money.format(result.walletBalance, result.currency)
        val what = if (form.income) "Income" else "Expense"
        val below = TransactionCreated.Warnings.NEGATIVE_BALANCE in result.warnings
        return Flash(
            message = "$what saved. $wallet held $balance after it.",
            warning = if (below) "$wallet is below zero." else null,
        )
    }

    private fun draftOf(form: EntryState) = EntryDraft(
        requestId = requestId.toString(),
        income = form.income,
        amount = form.amount,
        categoryId = form.categoryId?.toString(),
        walletId = form.walletId?.toString(),
        date = form.date.toString(),
        note = form.note,
    )

    /** Fill the form from an unsaved entry and take over its key. A damaged draft is ignored. */
    private fun restore(form: EntryState, draft: EntryDraft): EntryState =
        try {
            val restoredForm = form.copy(
                income = draft.income,
                amount = draft.amount,
                categoryId = draft.categoryId?.let(UUID::fromString),
                walletId = draft.walletId?.let(UUID::fromString),
                date = LocalDate.parse(draft.date),
                note = draft.note,
                restored = true,
            )
            requestId = UUID.fromString(draft.requestId)
            restoredForm
        } catch (_: IllegalArgumentException) {
            form
        } catch (_: DateTimeParseException) {
            form
        }

    /**
     * The default-wallet rule: keep a wallet already chosen; with exactly one wallet, that
     * one; otherwise the wallet last used in this space on this device; otherwise none, and
     * the user chooses. Never an arbitrary wallet.
     */
    private fun defaultWallet(chosen: UUID?, wallets: List<WalletView>, remembered: UUID?): UUID? {
        val ids = wallets.map { it.id }
        return when {
            chosen in ids -> chosen
            ids.size == 1 -> ids.single()
            remembered in ids -> remembered
            else -> null
        }
    }

    companion object {
        /** The longest note the server accepts. */
        const val MAX_NOTE = 500
    }
}
