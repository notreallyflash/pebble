package com.notreallyflash.pebble.ui

import com.notreallyflash.pebble.Flash
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Outcome
import com.notreallyflash.pebble.ui.wallets.CreateWalletViewModel
import com.notreallyflash.pebble.ui.wallets.WalletField
import java.math.BigDecimal
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class CreateWalletViewModelTest {
    @get:Rule
    val main = MainDispatcherRule()

    private val backend = FakeBackend()
    private val flash = MutableStateFlow<Flash?>(null)

    private fun form() = CreateWalletViewModel(backend, SPACE, "EUR", flash, today = TODAY, requestId = id(1))

    @Test
    fun `a wallet needs a name and a balance, and zero is a balance`() {
        val form = form()
        assertFalse(form.canSave(form.state.value))

        form.name("Cash")
        assertFalse("an empty balance is not zero", form.canSave(form.state.value))
        assertNull(form.balanceError(form.state.value))

        form.balance("0")
        assertTrue(form.canSave(form.state.value))

        form.balance("10.005")
        assertEquals("EUR has at most 2 decimal places.", form.balanceError(form.state.value))
        assertFalse(form.canSave(form.state.value))
    }

    @Test
    fun `the wallet is created in the space's currency from the day chosen`() {
        backend.walletAnswers = listOf(Outcome.Done(wallet(5, "Cash", "-20.00")))
        val form = form()
        form.name("  Cash ")
        form.balance("-20")

        form.save()

        val sent = backend.walletRequests.single()
        assertEquals("Cash", sent.name)
        assertEquals(BigDecimal("-20"), sent.openingBalance)
        assertEquals(TODAY, sent.openingDate)
        assertEquals("EUR", sent.expectedPrimaryCurrency)
        assertEquals(id(1), sent.clientRequestId)
        assertTrue(form.state.value.created)
        assertEquals(Flash("Cash added."), flash.value)
    }

    @Test
    fun `a retry after a lost answer is the same request`() {
        backend.walletAnswers = listOf(Outcome.Refused(ApiProblem.network()), Outcome.Done(wallet(5, "Cash")))
        val form = form()
        form.name("Cash")
        form.balance("100")

        form.save()
        assertFalse(form.state.value.created)
        assertEquals("Could not reach Pebble. Check your connection and try again.", form.state.value.failure)

        form.save()
        assertEquals(backend.walletRequests[0], backend.walletRequests[1])
        assertTrue(form.state.value.created)
    }

    @Test
    fun `a date the server does not accept is reported at the date`() {
        backend.walletAnswers = listOf(refusal("future-date", status = 422, detail = "The latest date accepted is 2027-01-03."))
        val form = form()
        form.name("Cash")
        form.balance("100")

        form.save()

        assertEquals("The latest date accepted is 2027-01-03.", form.state.value.fieldErrors[WalletField.DATE])
        assertNull(form.state.value.failure)
    }
}
