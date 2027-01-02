package com.notreallyflash.pebble.data

import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.api.models.WalletView
import java.math.BigDecimal
import java.time.LocalDate
import java.util.UUID
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

/**
 * The generated client against a local HTTP server that answers in the shapes the backend
 * documents (`backend/openapi.json`): what the app sends, and what it makes of the answers.
 */
class HttpBackendTest {
    private val server = MockWebServer()
    private val tokens = MemoryTokenStore()
    private lateinit var backend: HttpBackend

    private val space = UUID.fromString("11111111-1111-4111-8111-111111111111")
    private val wallet = UUID.fromString("22222222-2222-4222-8222-222222222222")
    private val category = UUID.fromString("33333333-3333-4333-8333-333333333333")
    private val account = UUID.fromString("44444444-4444-4444-8444-444444444444")
    private val transaction = UUID.fromString("55555555-5555-4555-8555-555555555555")

    @Before
    fun start() {
        server.start()
        backend = HttpBackend(server.url("/").toString().trimEnd('/'), tokens)
    }

    @After
    fun stop() {
        server.shutdown()
    }

    private fun json(body: String, status: Int = 200) = MockResponse()
        .setResponseCode(status)
        .setHeader("Content-Type", if (status < 400) "application/json" else "application/problem+json")
        .setBody(body)

    @Test
    fun `signing in sends no session and keeps the token it is given`() = runBlocking {
        tokens.token = "stale"
        server.enqueue(
            json(
                """{"account_id":"$account","token_type":"Bearer","token":"opaque-token",
                   "session":{"client_type":"android","created_at":"2027-01-02T10:00:00Z",
                   "idle_expires_at":"2027-01-09T10:00:00Z","absolute_expires_at":"2027-02-01T10:00:00Z"}}""",
            ),
        )

        val answer = backend.signIn("alex@example.com", "correct horse")

        assertEquals(Outcome.Done(Unit), answer)
        assertEquals("opaque-token", tokens.token)
        val request = server.takeRequest()
        assertEquals("/v1/auth/android/sign-in", request.path)
        assertNull(request.getHeader("Authorization"))
        val sent = Json.parseToJsonElement(request.body.readUtf8()).jsonObject
        assertEquals(JsonPrimitive("alex@example.com"), sent["email"])
        assertEquals(JsonPrimitive("correct horse"), sent["password"])
    }

    @Test
    fun `a refused sign-in leaves the device signed out`() = runBlocking {
        server.enqueue(
            json(
                """{"type":"urn:pebble:problem:invalid-credentials","title":"Sign-in failed","status":401,
                   "detail":"The email address or password is not correct."}""",
                status = 401,
            ),
        )

        val answer = backend.signIn("alex@example.com", "wrong")

        assertEquals("The email address or password is not correct.", (answer as Outcome.Refused).problem.detail)
        assertNull(tokens.token)
    }

    @Test
    fun `wallets are read with the bearer token and amounts stay exact decimals`() = runBlocking {
        tokens.token = "opaque-token"
        server.enqueue(
            json(
                """{"primary_currency":"EUR","currency_locked":true,"total_balance":"-79.50","wallets":[
                   {"id":"$wallet","space_id":"$space","name":"Everyday account","currency":"EUR",
                    "opening_balance":"0.10","opening_date":"2026-12-01","balance":"-79.50",
                    "warnings":["negative_balance"],"created_by":"$account","archived":false,"version":1,
                    "created_at":"2026-12-01T09:00:00.123456Z"}]}""",
            ),
        )

        val list = (backend.wallets(space) as Outcome.Done).value

        assertEquals(BigDecimal("-79.50"), list.totalBalance)
        val only = list.wallets.single()
        assertEquals(BigDecimal("0.10"), only.openingBalance)
        assertEquals(LocalDate.of(2026, 12, 1), only.openingDate)
        assertEquals(listOf(WalletView.Warnings.NEGATIVE_BALANCE), only.warnings)
        val request = server.takeRequest()
        assertEquals("/v1/spaces/$space/wallets", request.path)
        assertEquals("Bearer opaque-token", request.getHeader("Authorization"))
    }

    @Test
    fun `a transaction is sent as decimal strings with its request key`() = runBlocking {
        tokens.token = "opaque-token"
        val key = UUID.fromString("66666666-6666-4666-8666-666666666666")
        server.enqueue(
            json(
                """{"transaction":{"id":"$transaction","space_id":"$space","type":"expense","amount":"42.80",
                    "occurred_on":"2027-01-02","wallet_id":"$wallet","category_id":"$category","note":null,
                    "created_by":"$account","created_at":"2027-01-02T10:00:00Z"},
                   "wallet_balance":"3677.70","currency":"EUR","warnings":[]}""",
                status = 201,
            ),
        )

        val created = backend.createTransaction(
            space,
            TransactionRequest(
                amount = BigDecimal("42.80"),
                categoryId = category,
                clientRequestId = key,
                expectedPrimaryCurrency = "EUR",
                occurredOn = LocalDate.of(2027, 1, 2),
                type = TransactionRequest.Type.EXPENSE,
                walletId = wallet,
                note = null,
            ),
        )

        assertEquals(BigDecimal("3677.70"), (created as Outcome.Done).value.walletBalance)
        val request = server.takeRequest()
        assertEquals("POST", request.method)
        assertEquals("/v1/spaces/$space/transactions", request.path)
        val sent = Json.parseToJsonElement(request.body.readUtf8()).jsonObject
        assertEquals(JsonPrimitive("42.80"), sent["amount"])
        assertTrue("the amount is a JSON string, never a number", (sent["amount"] as JsonPrimitive).isString)
        assertEquals(JsonPrimitive("expense"), sent["type"])
        assertEquals(JsonPrimitive(key.toString()), sent["client_request_id"])
        assertEquals(JsonPrimitive("2027-01-02"), sent["occurred_on"])
        assertEquals(JsonPrimitive("EUR"), sent["expected_primary_currency"])
        assertTrue(sent["note"] == null || sent["note"] is JsonNull)
        assertEquals(
            setOf("amount", "category_id", "client_request_id", "expected_primary_currency", "occurred_on", "type", "wallet_id"),
            sent.keys - "note",
        )
    }

    @Test
    fun `a refusal arrives as its problem type and members`() = runBlocking {
        tokens.token = "opaque-token"
        server.enqueue(
            json(
                """{"type":"urn:pebble:problem:currency-changed","title":"The currency of this space has changed",
                   "status":409,"detail":"This space now uses USD. Check the amount and submit it again.",
                   "primary_currency":"USD","expected_primary_currency":"EUR"}""",
                status = 409,
            ),
        )

        val problem = (backend.categories(space) as Outcome.Refused).problem

        assertEquals("currency-changed", problem.slug)
        assertEquals("USD", problem.members["primary_currency"])
        assertEquals("opaque-token", tokens.token)
    }

    @Test
    fun `an ended session forgets the token and tells the app`() = runBlocking {
        tokens.token = "opaque-token"
        server.enqueue(json("""{"type":"urn:pebble:problem:unauthenticated","title":"Sign in","status":401}""", 401))

        val told = async(start = CoroutineStart.UNDISPATCHED) { backend.sessionEnded.first() }

        val answer = backend.recentTransactions(space, 5)

        assertEquals(ApiProblem.Kind.SIGNED_OUT, (answer as Outcome.Refused).problem.kind)
        assertNull(tokens.token)
        withTimeout(2_000) { told.await() }
        assertEquals("/v1/spaces/$space/transactions?limit=5", server.takeRequest().path)
    }

    @Test
    fun `no answer and a failed server both leave the outcome unknown`() = runBlocking {
        tokens.token = "opaque-token"
        server.enqueue(MockResponse().setResponseCode(502).setBody("Bad gateway"))
        // Nothing listens on port 1, so the connection is refused at once.
        val nowhere = HttpBackend("http://127.0.0.1:1", tokens)

        val lost = (nowhere.wallets(space) as Outcome.Refused).problem
        val failed = (backend.wallets(space) as Outcome.Refused).problem

        assertEquals(ApiProblem.Kind.NETWORK, lost.kind)
        assertEquals(ApiProblem.Kind.SERVER, failed.kind)
        assertTrue(lost.outcomeUnknown && failed.outcomeUnknown)
    }

    @Test
    fun `an answer the API never gives is a failed server, not a crash and not a success`() = runBlocking {
        tokens.token = "opaque-token"
        // A captive portal or a proxy answering in the server's place.
        server.enqueue(MockResponse().setResponseCode(304))
        server.enqueue(MockResponse().setResponseCode(200).setBody("<html>Sign in to the Wi-Fi</html>"))
        server.enqueue(json("""{"wallets": "none"}"""))

        repeat(3) {
            val problem = (backend.wallets(space) as Outcome.Refused).problem
            assertEquals(ApiProblem.Kind.SERVER, problem.kind)
            assertTrue(problem.outcomeUnknown)
        }
        assertEquals("the session is not ended by an answer that is not the server's", "opaque-token", tokens.token)
    }
}
