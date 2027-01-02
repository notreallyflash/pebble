package com.notreallyflash.pebble.ui

import com.notreallyflash.pebble.Flash
import com.notreallyflash.pebble.api.models.CategoryList
import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.EntryDraft
import com.notreallyflash.pebble.data.MemoryDeviceStore
import com.notreallyflash.pebble.data.Outcome
import com.notreallyflash.pebble.ui.entry.EntryField
import com.notreallyflash.pebble.ui.entry.EntryViewModel
import java.math.BigDecimal
import java.time.LocalDate
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class EntryViewModelTest {
    @get:Rule
    val main = MainDispatcherRule()

    private val backend = FakeBackend()
    private val device = MemoryDeviceStore()
    private val flash = MutableStateFlow<Flash?>(null)

    private val everyday = wallet(1, "Everyday account", "3720.50")
    private val savings = wallet(2, "Savings", "1100.00")
    private val groceries = category(10, "Groceries")
    private val transport = category(11, "Transport")
    private val salary = category(20, "Salary or wages", income = true)

    private val keys = generateSequence(100) { it + 1 }.map(::id).iterator()

    private fun form(): EntryViewModel {
        backend.categoriesAnswer = Outcome.Done(CategoryList(expense = listOf(groceries, transport), income = listOf(salary)))
        return EntryViewModel(
            backend = backend,
            device = device,
            spaceId = SPACE,
            currency = "EUR",
            flash = flash,
            today = TODAY,
            newRequestId = { keys.next() },
            io = main.dispatcher,
        )
    }

    private fun filled(vararg wallets: com.notreallyflash.pebble.api.models.WalletView = arrayOf(everyday)): EntryViewModel {
        backend.walletsAnswer = Outcome.Done(walletList(*wallets))
        return form().apply {
            amount("42.80")
            category(groceries.id)
        }
    }

    @Test
    fun `the form opens as an expense dated today with nothing to save yet`() {
        backend.walletsAnswer = Outcome.Done(walletList(everyday))
        val form = form()
        val state = form.state.value

        assertFalse(state.loading)
        assertFalse(state.income)
        assertEquals(TODAY, state.date)
        assertEquals(listOf(groceries, transport), state.categories)
        assertFalse(form.canSave(state))
        assertNull("an empty amount is not an error yet", form.amountError(state))
    }

    @Test
    fun `the only wallet is chosen, and with several the user chooses`() {
        backend.walletsAnswer = Outcome.Done(walletList(everyday, wallet(3, "Closed", archived = true)))
        assertEquals(everyday.id, form().state.value.walletId)

        backend.walletsAnswer = Outcome.Done(walletList(everyday, savings))
        val several = form()
        assertNull("never an arbitrary wallet", several.state.value.walletId)
        several.amount("5")
        several.category(groceries.id)
        assertFalse(several.canSave(several.state.value))
        several.wallet(savings.id)
        assertTrue(several.canSave(several.state.value))
    }

    @Test
    fun `the wallet last used in this space on this device is preselected`() {
        device.rememberWallet(SPACE, savings.id)
        backend.walletsAnswer = Outcome.Done(walletList(everyday, savings))
        assertEquals(savings.id, form().state.value.walletId)

        device.rememberWallet(SPACE, id(77))
        assertNull("a wallet that no longer exists is not used", form().state.value.walletId)
    }

    @Test
    fun `save stays off until the amount, category and wallet are valid`() {
        backend.walletsAnswer = Outcome.Done(walletList(everyday))
        val form = form()

        form.amount("0")
        form.category(groceries.id)
        assertEquals("Enter an amount greater than 0.", form.amountError(form.state.value))
        assertFalse(form.canSave(form.state.value))

        form.amount("1.005")
        assertEquals("EUR has at most 2 decimal places.", form.amountError(form.state.value))
        assertFalse(form.canSave(form.state.value))

        form.amount("42,80")
        assertNull(form.amountError(form.state.value))
        assertTrue(form.canSave(form.state.value))
    }

    @Test
    fun `changing the type drops a category of the other type`() {
        val form = filled()
        form.income(true)

        assertNull(form.state.value.categoryId)
        assertEquals(listOf(salary), form.state.value.categories)
        assertFalse(form.canSave(form.state.value))
    }

    @Test
    fun `a saved entry is sent once, reported, and leaves nothing behind`() {
        val form = filled()
        form.note("  Weekly shop  ")
        backend.transactionAnswers = listOf({ request -> Outcome.Done(created(request, "3677.70")) })

        form.save()

        val sent = backend.transactionRequests.single()
        assertEquals(BigDecimal("42.80"), sent.amount)
        assertEquals(TransactionRequest.Type.EXPENSE, sent.type)
        assertEquals(groceries.id, sent.categoryId)
        assertEquals(everyday.id, sent.walletId)
        assertEquals(TODAY, sent.occurredOn)
        assertEquals("EUR", sent.expectedPrimaryCurrency)
        assertEquals("Weekly shop", sent.note)
        assertEquals(id(100), sent.clientRequestId)
        assertTrue(form.state.value.saved)
        assertEquals(Flash("Expense saved. Everyday account held €3,677.70 after it."), flash.value?.copy(message = flash.value!!.message.replace("\u00a0", " ")))
        assertNull(device.draft(SPACE))
        assertEquals(everyday.id, device.lastWallet(SPACE))
    }

    @Test
    fun `a balance below zero is reported as a warning and does not block the entry`() {
        val form = filled()
        backend.transactionAnswers = listOf({ request -> Outcome.Done(created(request, "-5.00", belowZero = true)) })

        form.save()

        assertTrue(form.state.value.saved)
        assertEquals("Everyday account is below zero.", flash.value?.warning)
    }

    @Test
    fun `a blank note is sent as no note`() {
        val form = filled()
        form.note("   ")
        backend.transactionAnswers = listOf({ request -> Outcome.Done(created(request, "1.00")) })

        form.save()

        assertNull(backend.transactionRequests.single().note)
    }

    @Test
    fun `when no answer arrives the entry is kept and the retry is the same request`() {
        val form = filled()
        backend.transactionAnswers = listOf(
            { _ -> Outcome.Refused(ApiProblem.network()) },
            { request -> Outcome.Done(created(request, "3677.70")) },
        )

        form.save()

        assertFalse(form.state.value.saved)
        assertTrue(form.state.value.failure!!.startsWith("Not saved yet."))
        assertEquals(id(100).toString(), device.draft(SPACE)?.requestId)
        assertTrue(form.canSave(form.state.value))

        form.save()

        assertEquals(2, backend.transactionRequests.size)
        assertEquals(backend.transactionRequests[0], backend.transactionRequests[1])
        assertTrue(form.state.value.saved)
        assertNull(device.draft(SPACE))
    }

    @Test
    fun `an entry left unsaved comes back with its key after the app was closed`() {
        device.saveDraft(
            SPACE,
            EntryDraft(
                requestId = id(555).toString(),
                income = true,
                amount = "3200",
                categoryId = salary.id.toString(),
                walletId = savings.id.toString(),
                date = "2026-12-31",
                note = "December",
            ),
        )
        backend.walletsAnswer = Outcome.Done(walletList(everyday, savings))
        backend.transactionAnswers = listOf({ request -> Outcome.Done(created(request, "4300.00")) })

        val form = form()
        val state = form.state.value

        assertTrue(state.restored)
        assertTrue(state.income)
        assertEquals("3200", state.amount)
        assertEquals(salary.id, state.categoryId)
        assertEquals(savings.id, state.walletId)
        assertEquals(LocalDate.of(2026, 12, 31), state.date)

        form.save()

        assertEquals(id(555), backend.transactionRequests.single().clientRequestId)
        assertEquals("Income saved. Savings held €4,300.00 after it.", flash.value?.message?.replace("\u00a0", " "))
    }

    @Test
    fun `a damaged draft is ignored`() {
        device.saveDraft(SPACE, EntryDraft("not-a-uuid", false, "1", null, null, "never", ""))
        backend.walletsAnswer = Outcome.Done(walletList(everyday))

        val state = form().state.value

        assertFalse(state.restored)
        assertEquals("", state.amount)
    }

    @Test
    fun `an archived category is reported at the category and has to be chosen again`() {
        val form = filled()
        backend.transactionAnswers = listOf({ _ -> refusal("category-archived", detail = "This category is archived.") })

        form.save()

        val state = form.state.value
        assertEquals("This category is archived.", state.fieldErrors[EntryField.CATEGORY])
        assertNull(state.categoryId)
        assertNull(state.failure)
        assertFalse(form.canSave(state))
        assertNull("the server wrote nothing, so nothing waits to be retried", device.draft(SPACE))
    }

    @Test
    fun `a date the wallet does not accept is reported at the date`() {
        val form = filled()
        backend.transactionAnswers = listOf({ _ -> refusal("before-opening-date", detail = "This wallet opens on 2026-12-01.") })

        form.save()

        assertEquals("This wallet opens on 2026-12-01.", form.state.value.fieldErrors[EntryField.DATE])
        form.date(LocalDate.of(2026, 12, 1))
        assertTrue(form.state.value.fieldErrors.isEmpty())
    }

    @Test
    fun `a changed currency is explained and nothing is recorded`() {
        val form = filled()
        backend.transactionAnswers = listOf(
            { _ -> refusal("currency-changed", detail = "This space now uses USD. Check the amount and submit it again.") },
        )

        form.save()

        assertEquals("This space now uses USD. Check the amount and submit it again.", form.state.value.failure)
        assertFalse(form.state.value.saved)
        assertNull(flash.value)
    }

    @Test
    fun `an ended session keeps the entry and its key for when the user is back`() {
        val form = filled()
        backend.transactionAnswers = listOf(
            { _ -> Outcome.Refused(ApiProblem(ApiProblem.Kind.SIGNED_OUT, status = 401)) },
        )

        form.save()

        assertEquals("Sign in again to save this entry.", form.state.value.failure)
        assertFalse(form.state.value.saved)
        val kept = device.draft(SPACE)
        assertEquals(backend.transactionRequests.single().clientRequestId.toString(), kept?.requestId)
        assertEquals("42.80", kept?.amount)

        // Signed in again: the form comes back as it was, and saving it is the same request.
        backend.transactionAnswers = listOf({ request -> Outcome.Done(created(request, "3677.70")) })
        val back = form()
        assertTrue(back.state.value.restored)
        back.save()
        assertEquals(
            backend.transactionRequests.first().clientRequestId,
            backend.transactionRequests.last().clientRequestId,
        )
        assertNull(device.draft(SPACE))
    }

    @Test
    fun `a key already used for another entry is reported and not silently reused`() {
        val form = filled()
        backend.transactionAnswers = listOf(
            { _ -> refusal("idempotency-key-reuse") },
            { request -> Outcome.Done(created(request, "1.00")) },
        )

        form.save()
        assertTrue(form.state.value.failure!!.startsWith("This entry was already saved differently."))

        form.save()
        assertNotEquals(backend.transactionRequests[0].clientRequestId, backend.transactionRequests[1].clientRequestId)
    }

    @Test
    fun `wallets and categories that cannot be read are a problem the user can retry`() {
        backend.walletsAnswer = Outcome.Refused(ApiProblem.network())
        val form = form()
        assertEquals(ApiProblem.Kind.NETWORK, form.state.value.loadProblem?.kind)

        backend.walletsAnswer = Outcome.Done(walletList(everyday))
        form.load()

        assertNull(form.state.value.loadProblem)
        assertEquals(everyday.id, form.state.value.walletId)
    }

}
