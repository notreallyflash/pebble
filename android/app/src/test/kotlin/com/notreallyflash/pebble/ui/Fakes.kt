package com.notreallyflash.pebble.ui

import com.notreallyflash.pebble.api.models.CategoryList
import com.notreallyflash.pebble.api.models.CategoryView
import com.notreallyflash.pebble.api.models.ProfileView
import com.notreallyflash.pebble.api.models.RecentTransactions
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.api.models.TransactionCreated
import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.api.models.TransactionView
import com.notreallyflash.pebble.api.models.WalletList
import com.notreallyflash.pebble.api.models.WalletRequest
import com.notreallyflash.pebble.api.models.WalletView
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.EntryDraft
import com.notreallyflash.pebble.data.Outcome
import java.math.BigDecimal
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.UUID

val SPACE: UUID = UUID.fromString("11111111-1111-4111-8111-111111111111")
val ACCOUNT: UUID = UUID.fromString("44444444-4444-4444-8444-444444444444")
val MOMENT: OffsetDateTime = OffsetDateTime.of(2026, 12, 1, 9, 0, 0, 0, ZoneOffset.UTC)
val TODAY: LocalDate = LocalDate.of(2027, 1, 2)

fun id(number: Int): UUID = UUID.fromString("00000000-0000-4000-8000-%012d".format(number))

fun wallet(number: Int, name: String, balance: String = "100.00", archived: Boolean = false) = WalletView(
    archived = archived,
    balance = BigDecimal(balance),
    createdAt = MOMENT,
    createdBy = ACCOUNT,
    currency = "EUR",
    id = id(number),
    name = name,
    openingBalance = BigDecimal(balance),
    openingDate = LocalDate.of(2026, 12, 1),
    spaceId = SPACE,
    version = 1,
    warnings = emptyList(),
)

fun walletList(vararg wallets: WalletView) = WalletList(
    currencyLocked = wallets.isNotEmpty(),
    primaryCurrency = "EUR",
    totalBalance = wallets.fold(BigDecimal.ZERO) { sum, wallet -> sum + wallet.balance },
    wallets = wallets.toList(),
)

fun category(number: Int, name: String, income: Boolean = false) = CategoryView(
    archived = false,
    createdAt = MOMENT,
    domainKey = null,
    iconKey = "generic",
    id = id(number),
    kind = if (income) CategoryView.Kind.INCOME else CategoryView.Kind.EXPENSE,
    name = name,
    recentlyUsed = false,
    spaceId = SPACE,
    version = 1,
)

fun created(request: TransactionRequest, balance: String, belowZero: Boolean = false) = TransactionCreated(
    currency = "EUR",
    transaction = TransactionView(
        amount = request.amount,
        categoryId = request.categoryId,
        createdAt = MOMENT,
        createdBy = ACCOUNT,
        id = id(900),
        note = request.note,
        occurredOn = request.occurredOn,
        spaceId = SPACE,
        type = if (request.type == TransactionRequest.Type.INCOME) TransactionView.Type.INCOME else TransactionView.Type.EXPENSE,
        walletId = request.walletId,
    ),
    walletBalance = BigDecimal(balance),
    warnings = if (belowZero) listOf(TransactionCreated.Warnings.NEGATIVE_BALANCE) else emptyList(),
)

fun personalSpace(id: UUID = SPACE) = SpaceView(
    archived = false,
    createdAt = MOMENT,
    currencyLocked = true,
    id = id,
    name = "Personal",
    primaryCurrency = "EUR",
    role = SpaceView.Role.OWNER,
    type = SpaceView.Type.PERSONAL,
    version = 1,
)

fun draft(key: UUID, amount: String = "42.80") = EntryDraft(
    requestId = key.toString(),
    income = false,
    amount = amount,
    categoryId = null,
    walletId = null,
    date = TODAY.toString(),
    note = "",
)

fun refusal(slug: String, status: Int = 409, detail: String? = null) =
    Outcome.Refused(ApiProblem(ApiProblem.Kind.REFUSED, status = status, slug = slug, detail = detail))

/** A backend that answers from lists set up by the test and records what it was asked. */
class FakeBackend : Backend {
    var walletsAnswer: Outcome<WalletList> = Outcome.Done(walletList())
    var categoriesAnswer: Outcome<CategoryList> = Outcome.Done(CategoryList(expense = emptyList(), income = emptyList()))

    /** Answers to successive attempts to create a transaction; the last one repeats. */
    var transactionAnswers: List<(TransactionRequest) -> Outcome<TransactionCreated>> = emptyList()
    val transactionRequests = mutableListOf<TransactionRequest>()

    var walletAnswers: List<Outcome<WalletView>> = emptyList()
    val walletRequests = mutableListOf<WalletRequest>()

    override suspend fun signIn(email: String, password: String): Outcome<Unit> = Outcome.Done(Unit)

    var signOuts = 0
    var spacesAnswer: Outcome<List<SpaceView>> = Outcome.Done(emptyList())

    override suspend fun signOut() {
        signOuts += 1
    }

    override suspend fun profile(): Outcome<ProfileView> = Outcome.Refused(ApiProblem.network())

    override suspend fun spaces(): Outcome<List<SpaceView>> = spacesAnswer

    override suspend fun openPersonalSpace(currency: String): Outcome<SpaceView> = Outcome.Refused(ApiProblem.network())

    override suspend fun wallets(spaceId: UUID): Outcome<WalletList> = walletsAnswer

    override suspend fun createWallet(spaceId: UUID, request: WalletRequest): Outcome<WalletView> {
        walletRequests += request
        return walletAnswers[minOf(walletRequests.size, walletAnswers.size) - 1]
    }

    override suspend fun categories(spaceId: UUID): Outcome<CategoryList> = categoriesAnswer

    override suspend fun recentTransactions(spaceId: UUID, limit: Int): Outcome<RecentTransactions> =
        Outcome.Done(RecentTransactions(currency = "EUR", transactions = emptyList()))

    override suspend fun createTransaction(spaceId: UUID, request: TransactionRequest): Outcome<TransactionCreated> {
        transactionRequests += request
        return transactionAnswers[minOf(transactionRequests.size, transactionAnswers.size) - 1](request)
    }
}
