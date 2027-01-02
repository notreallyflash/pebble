package com.notreallyflash.pebble.journey

import com.notreallyflash.pebble.AppContainer
import com.notreallyflash.pebble.api.models.RecentTransaction
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.HttpBackend
import com.notreallyflash.pebble.data.MemoryDeviceStore
import com.notreallyflash.pebble.data.MemoryTokenStore
import com.notreallyflash.pebble.data.Outcome
import com.notreallyflash.pebble.ui.MainDispatcherRule
import com.notreallyflash.pebble.ui.SessionState
import com.notreallyflash.pebble.ui.SessionViewModel
import com.notreallyflash.pebble.ui.entry.EntryField
import com.notreallyflash.pebble.ui.entry.EntryViewModel
import com.notreallyflash.pebble.ui.home.OverviewViewModel
import com.notreallyflash.pebble.ui.setup.SetupViewModel
import com.notreallyflash.pebble.ui.signin.SignInViewModel
import com.notreallyflash.pebble.ui.wallets.CreateWalletViewModel
import java.math.BigDecimal
import java.time.LocalDate
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.TimeoutCancellationException
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/**
 * The first finance journey against a real Pebble backend: the app's own HTTP client and the
 * view models behind each screen, with nothing faked. Only the screens themselves (Compose)
 * and the Keystore are outside it.
 *
 * It runs when `PEBBLE_JOURNEY_URL` names a backend whose database holds the account in
 * `PEBBLE_JOURNEY_EMAIL` and `PEBBLE_JOURNEY_PASSWORD` with no personal space yet; the
 * Android workflow sets that up on a disposable stack. Without the variable it is skipped.
 */
class JourneyTest {
    @get:Rule
    val main = MainDispatcherRule()

    private val url: String? = System.getenv("PEBBLE_JOURNEY_URL")
    private val email: String = System.getenv("PEBBLE_JOURNEY_EMAIL").orEmpty()
    private val password: String = System.getenv("PEBBLE_JOURNEY_PASSWORD").orEmpty()

    @Before
    fun needsBackend() {
        assumeTrue("PEBBLE_JOURNEY_URL is not set: no backend to run the journey against", url != null)
    }

    private fun <T> StateFlow<T>.await(what: String, done: (T) -> Boolean): T = runBlocking {
        try {
            withTimeout(20_000) { first(done) }
        } catch (_: TimeoutCancellationException) {
            throw AssertionError("Timed out waiting for: $what. Last state: $value")
        }
    }

    @Test
    fun `sign in, set up, add a wallet, record money, and see it`() {
        val tokens = MemoryTokenStore()
        val device = MemoryDeviceStore()
        val backend = HttpBackend(url!!, tokens)
        val container = AppContainer(backend, tokens, device, backend.sessionEnded)
        val today = LocalDate.now()

        // Signed out at first.
        val session = SessionViewModel(container, io = main.dispatcher)
        assertEquals(SessionState.SignedOut, session.state.await("the signed-out state") { it != SessionState.Starting })

        // A wrong password is refused in the server's words, and nothing is kept.
        val signIn = SignInViewModel(backend)
        signIn.email(email)
        signIn.password("not the password")
        signIn.submit()
        val refusedSignIn = signIn.state.await("the refused sign-in") { !it.working && it.failure != null }
        assertTrue(refusedSignIn.failure!!.isNotBlank())
        assertNull(tokens.token)

        // Sign in.
        signIn.password(password)
        signIn.submit()
        signIn.state.await("the sign-in") { it.signedIn }
        assertNotNull(tokens.token)

        // A new account has no personal space: the currency is asked once.
        session.refresh()
        assertEquals(SessionState.NeedsSpace, session.state.await("the missing space") { it is SessionState.NeedsSpace })
        val setup = SetupViewModel(backend, Locale.GERMANY)
        assertEquals("EUR", setup.state.value.currency)
        setup.submit()
        setup.state.await("the personal space") { it.opened }
        session.refresh()
        val ready = session.state.await("the ready session") { it is SessionState.Ready } as SessionState.Ready
        val space = ready.space
        assertEquals(SpaceView.Type.PERSONAL, space.type)
        assertEquals("EUR", space.primaryCurrency)

        // The overview of an empty space: no wallets, nothing recorded, and a zero total.
        val overview = OverviewViewModel(backend, space.id)
        overview.refresh()
        val empty = overview.state.await("the empty overview") { !it.loading }
        assertNull(empty.problem)
        assertTrue(empty.wallets!!.wallets.isEmpty())
        assertTrue(empty.recent!!.isEmpty())
        assertEquals(0, empty.wallets!!.totalBalance.signum())

        // Add a wallet that opened a month ago with 1,000.00.
        val opened = today.minusDays(30)
        val addWallet = CreateWalletViewModel(backend, space.id, "EUR", container.flash, today = today)
        addWallet.name("Everyday account")
        addWallet.balance("1000")
        addWallet.date(opened)
        assertTrue(addWallet.canSave(addWallet.state.value))
        addWallet.save()
        addWallet.state.await("the new wallet") { it.created }
        assertEquals("Everyday account added.", container.flash.value?.message)

        // Quick entry: sixteen predefined categories, and the only wallet is preselected.
        val expenseKey = UUID.randomUUID()
        val expense = EntryViewModel(
            backend, device, space.id, "EUR", container.flash,
            today = today, newRequestId = { expenseKey }, io = main.dispatcher,
        )
        val form = expense.state.await("the entry form") { !it.loading }
        assertNull(form.loadProblem)
        assertEquals(12, form.expenseCategories.size)
        assertEquals(4, form.incomeCategories.size)
        assertEquals("Groceries", form.expenseCategories.first().name)
        val wallet = form.wallets.single()
        assertEquals(wallet.id, form.walletId)
        assertEquals(0, wallet.balance.compareTo(BigDecimal("1000")))

        // An expense of 42.80 on groceries.
        val groceries = form.expenseCategories.first { it.domainKey == "groceries" }
        expense.amount("42.80")
        expense.category(groceries.id)
        expense.note("Weekly shop")
        assertTrue(expense.canSave(expense.state.value))
        expense.save()
        expense.state.await("the saved expense") { it.saved }
        assertEquals("Expense saved. Everyday account held €957.20 after it.", container.flash.value?.message)
        assertNull(container.flash.value?.warning)
        assertNull("nothing waits to be retried", device.draft(space.id))
        assertEquals(wallet.id, device.lastWallet(space.id))

        // Income of 3,200 as salary.
        val income = EntryViewModel(backend, device, space.id, "EUR", container.flash, today = today, io = main.dispatcher)
        val incomeForm = income.state.await("the second entry form") { !it.loading }
        assertTrue("the category just used is marked as recent", incomeForm.expenseCategories.first { it.id == groceries.id }.recentlyUsed)
        income.income(true)
        income.amount("3200")
        income.category(income.state.value.incomeCategories.first { it.domainKey == "salary" }.id)
        income.save()
        income.state.await("the saved income") { it.saved }
        assertEquals("Income saved. Everyday account held €4,157.20 after it.", container.flash.value?.message)

        // The same expense sent again, as a retry after a lost answer would send it, is not
        // recorded twice: the server returns the first result, with the balance as it was then.
        val recordedBefore = (runBlocking { backend.recentTransactions(space.id, 100) } as Outcome.Done).value.transactions
        val first = recordedBefore.single { it.type == RecentTransaction.Type.EXPENSE }
        val again = runBlocking {
            backend.createTransaction(
                space.id,
                TransactionRequest(
                    amount = BigDecimal("42.80"),
                    categoryId = groceries.id,
                    clientRequestId = expenseKey,
                    expectedPrimaryCurrency = "EUR",
                    occurredOn = today,
                    type = TransactionRequest.Type.EXPENSE,
                    walletId = wallet.id,
                    note = "Weekly shop",
                ),
            )
        }
        val replayed = (again as Outcome.Done).value
        assertEquals(first.id, replayed.transaction.id)
        assertEquals(0, replayed.walletBalance.compareTo(BigDecimal("957.20")))

        // An entry dated before the wallet opened is refused at the date, and nothing is written.
        val early = EntryViewModel(backend, device, space.id, "EUR", container.flash, today = today, io = main.dispatcher)
        early.state.await("the third entry form") { !it.loading }
        early.amount("5")
        early.category(groceries.id)
        early.date(opened.minusDays(1))
        early.save()
        val refused = early.state.await("the refused entry") { !it.saving && it.fieldErrors.isNotEmpty() }
        assertNotNull(refused.fieldErrors[EntryField.DATE])
        assertNull(device.draft(space.id))

        // The overview now shows the server's figures: one wallet, 4,157.20, two entries, newest first.
        overview.refresh()
        val after = overview.state.await("the overview after recording") { !it.loading && it.recent?.size == 2 }
        assertNull(after.problem)
        assertEquals(0, after.wallets!!.totalBalance.compareTo(BigDecimal("4157.20")))
        assertEquals(0, after.wallets!!.wallets.single().balance.compareTo(BigDecimal("4157.20")))
        assertEquals(listOf("Salary or wages", "Groceries"), after.recent!!.map { it.categoryName })
        assertEquals(listOf("Everyday account", "Everyday account"), after.recent!!.map { it.walletName })
        assertEquals("Weekly shop", after.recent!!.last().note)

        // Sign out: the token is gone, and the server no longer accepts it.
        val token = tokens.token
        session.signOut()
        session.state.await("the signed-out state after signing out") { it == SessionState.SignedOut }
        assertNull(tokens.token)
        tokens.token = token
        val stale = runBlocking { backend.wallets(space.id) }
        assertEquals(ApiProblem.Kind.SIGNED_OUT, (stale as Outcome.Refused).problem.kind)
    }
}
