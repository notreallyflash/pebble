package com.notreallyflash.pebble.data

import com.notreallyflash.pebble.api.apis.AuthApi
import com.notreallyflash.pebble.api.apis.CategoriesApi
import com.notreallyflash.pebble.api.apis.MeApi
import com.notreallyflash.pebble.api.apis.TransactionsApi
import com.notreallyflash.pebble.api.apis.WalletsApi
import com.notreallyflash.pebble.api.infrastructure.ApiClient
import com.notreallyflash.pebble.api.infrastructure.ClientError
import com.notreallyflash.pebble.api.infrastructure.ClientException
import com.notreallyflash.pebble.api.infrastructure.ServerError
import com.notreallyflash.pebble.api.infrastructure.ServerException
import com.notreallyflash.pebble.api.models.CategoryList
import com.notreallyflash.pebble.api.models.PersonalSpaceRequest
import com.notreallyflash.pebble.api.models.ProfileView
import com.notreallyflash.pebble.api.models.RecentTransactions
import com.notreallyflash.pebble.api.models.SignInRequest
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.api.models.TransactionCreated
import com.notreallyflash.pebble.api.models.TransactionRequest
import com.notreallyflash.pebble.api.models.WalletList
import com.notreallyflash.pebble.api.models.WalletRequest
import com.notreallyflash.pebble.api.models.WalletView
import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.serialization.SerializationException
import okhttp3.OkHttpClient

/**
 * Everything the app asks of the Pebble backend. The screens depend on this interface, so
 * their logic is tested without a network; [HttpBackend] is the real one.
 */
interface Backend {
    /** Signs in and keeps the session token on this device. */
    suspend fun signIn(email: String, password: String): Outcome<Unit>

    /** Ends the session on the server, then forgets the token whatever the answer was. */
    suspend fun signOut()

    suspend fun profile(): Outcome<ProfileView>

    suspend fun spaces(): Outcome<List<SpaceView>>

    suspend fun openPersonalSpace(currency: String): Outcome<SpaceView>

    suspend fun wallets(spaceId: UUID): Outcome<WalletList>

    suspend fun createWallet(spaceId: UUID, request: WalletRequest): Outcome<WalletView>

    suspend fun categories(spaceId: UUID): Outcome<CategoryList>

    suspend fun recentTransactions(spaceId: UUID, limit: Int): Outcome<RecentTransactions>

    suspend fun createTransaction(spaceId: UUID, request: TransactionRequest): Outcome<TransactionCreated>
}

/**
 * The backend over HTTP, through the client generated from `backend/openapi.json`.
 *
 * The generated client adds the bearer token to every request it has one for. Sign-in must
 * carry none (the server refuses a sign-in that presents a session), so the token is dropped
 * before signing in.
 */
class HttpBackend(
    baseUrl: String,
    private val tokens: TokenStore,
    client: OkHttpClient = OkHttpClient(),
) : Backend {
    private val auth = configured(AuthApi(baseUrl, client))
    private val me = configured(MeApi(baseUrl, client))
    private val walletsApi = configured(WalletsApi(baseUrl, client))
    private val categoriesApi = configured(CategoriesApi(baseUrl, client))
    private val transactionsApi = configured(TransactionsApi(baseUrl, client))

    private val ended = MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    /** Emits when the server says the session is over; the token is already forgotten. */
    val sessionEnded: SharedFlow<Unit> get() = ended

    override suspend fun signIn(email: String, password: String): Outcome<Unit> {
        tokens.token = null
        val answer = attempt { auth.androidSignInV1AuthAndroidSignInPost(SignInRequest(email, password)) }
        return when (answer) {
            is Outcome.Done -> {
                tokens.token = answer.value.token
                Outcome.Done(Unit)
            }
            is Outcome.Refused -> answer
        }
    }

    override suspend fun signOut() {
        attempt { auth.signOutV1AuthSessionDelete() }
        tokens.token = null
    }

    override suspend fun profile() = signedIn { me.readProfileV1MeProfileGet() }

    override suspend fun spaces() = signedIn { me.readSpacesV1MeSpacesGet().spaces }

    override suspend fun openPersonalSpace(currency: String) =
        signedIn { me.openPersonalSpaceV1MePersonalSpacePost(PersonalSpaceRequest(currency)) }

    override suspend fun wallets(spaceId: UUID) =
        signedIn { walletsApi.readWalletsV1SpacesSpaceIdWalletsGet(spaceId) }

    override suspend fun createWallet(spaceId: UUID, request: WalletRequest) =
        signedIn { walletsApi.createWalletV1SpacesSpaceIdWalletsPost(spaceId, request) }

    override suspend fun categories(spaceId: UUID) =
        signedIn { categoriesApi.readCategoriesV1SpacesSpaceIdCategoriesGet(spaceId) }

    override suspend fun recentTransactions(spaceId: UUID, limit: Int) =
        signedIn { transactionsApi.readRecentTransactionsV1SpacesSpaceIdTransactionsGet(spaceId, limit) }

    override suspend fun createTransaction(spaceId: UUID, request: TransactionRequest) =
        signedIn { transactionsApi.createTransactionV1SpacesSpaceIdTransactionsPost(spaceId, request) }

    private fun <T : ApiClient> configured(api: T): T {
        api.accessTokenProvider = { tokens.token }
        return api
    }

    /** A call made with the session: a `401` ends the session for the whole app. */
    private suspend fun <T> signedIn(call: suspend () -> T): Outcome<T> {
        val answer = attempt(call)
        if (answer is Outcome.Refused && answer.problem.kind == ApiProblem.Kind.SIGNED_OUT) {
            tokens.token = null
            ended.tryEmit(Unit)
        }
        return answer
    }

    private suspend fun <T> attempt(call: suspend () -> T): Outcome<T> =
        try {
            Outcome.Done(call())
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (refusal: ClientException) {
            val body = (refusal.response as? ClientError<*>)?.body as? String
            Outcome.Refused(ApiProblem.fromResponse(refusal.statusCode, body))
        } catch (failure: ServerException) {
            val body = (failure.response as? ServerError<*>)?.body as? String
            Outcome.Refused(ApiProblem.fromResponse(failure.statusCode, body))
        } catch (_: IOException) {
            Outcome.Refused(ApiProblem.network())
        } catch (_: SerializationException) {
            // An answer the app cannot read: treat it as a failed server, never as success.
            Outcome.Refused(ApiProblem(ApiProblem.Kind.SERVER))
        } catch (_: UnsupportedOperationException) {
            // A redirect or an informational answer, which this API never sends: something
            // between the app and the server answered instead.
            Outcome.Refused(ApiProblem(ApiProblem.Kind.SERVER))
        } catch (_: IllegalStateException) {
            // The generated client could not make sense of the exchange. Cancellation is not
            // caught here: it is not an IllegalStateException the client throws, and
            // CancellationException is rethrown below.
            Outcome.Refused(ApiProblem(ApiProblem.Kind.SERVER))
        }
}
