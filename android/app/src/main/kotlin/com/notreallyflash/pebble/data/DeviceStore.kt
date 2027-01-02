package com.notreallyflash.pebble.data

import android.content.Context
import java.util.UUID
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json

/**
 * An entry the user asked to save and the server has not yet confirmed, with the request key
 * it was sent under. Kept on the device so that a retry, even after the app was closed, is
 * the same request and can never create a second transaction.
 */
@Serializable
data class EntryDraft(
    val requestId: String,
    val income: Boolean,
    val amount: String,
    val categoryId: String?,
    val walletId: String?,
    val date: String,
    val note: String,
)

/**
 * What this device remembers per space. None of it is sent anywhere.
 *
 * It belongs to one account. It outlives a session the server ended, so that an entry whose
 * outcome is unknown can still be sent again under its key after signing in; [claim] makes
 * sure another account never sees it.
 */
interface DeviceStore {
    /**
     * Says whose device data this is from now on. If it belonged to another account,
     * everything is forgotten first. [account] is any identifier that is the account's alone.
     */
    fun claim(account: UUID)

    /** The wallet last used for an entry in this space on this device, if any. */
    fun lastWallet(spaceId: UUID): UUID?

    fun rememberWallet(spaceId: UUID, walletId: UUID)

    fun draft(spaceId: UUID): EntryDraft?

    fun saveDraft(spaceId: UUID, draft: EntryDraft)

    fun clearDraft(spaceId: UUID)

    /** Forget everything, when the user signs out. */
    fun clear()
}

class MemoryDeviceStore : DeviceStore {
    private val wallets = mutableMapOf<UUID, UUID>()
    private val drafts = mutableMapOf<UUID, EntryDraft>()
    private var owner: UUID? = null

    override fun claim(account: UUID) {
        if (owner != null && owner != account) clear()
        owner = account
    }

    override fun lastWallet(spaceId: UUID): UUID? = wallets[spaceId]

    override fun rememberWallet(spaceId: UUID, walletId: UUID) {
        wallets[spaceId] = walletId
    }

    override fun draft(spaceId: UUID): EntryDraft? = drafts[spaceId]

    override fun saveDraft(spaceId: UUID, draft: EntryDraft) {
        drafts[spaceId] = draft
    }

    override fun clearDraft(spaceId: UUID) {
        drafts.remove(spaceId)
    }

    override fun clear() {
        wallets.clear()
        drafts.clear()
        owner = null
    }
}

class PreferencesDeviceStore(context: Context) : DeviceStore {
    private val preferences =
        context.applicationContext.getSharedPreferences("pebble.device", Context.MODE_PRIVATE)

    override fun claim(account: UUID) {
        val owner = preferences.getString(OWNER, null)
        if (owner == account.toString()) return
        // commit, not apply: another account's data is gone before anything reads it.
        preferences.edit().clear().putString(OWNER, account.toString()).commit()
    }

    override fun lastWallet(spaceId: UUID): UUID? =
        preferences.getString("wallet.$spaceId", null)?.let {
            try {
                UUID.fromString(it)
            } catch (_: IllegalArgumentException) {
                null
            }
        }

    override fun rememberWallet(spaceId: UUID, walletId: UUID) {
        preferences.edit().putString("wallet.$spaceId", walletId.toString()).apply()
    }

    override fun draft(spaceId: UUID): EntryDraft? =
        preferences.getString("draft.$spaceId", null)?.let {
            try {
                Json.decodeFromString(EntryDraft.serializer(), it)
            } catch (_: SerializationException) {
                null
            } catch (_: IllegalArgumentException) {
                null
            }
        }

    override fun saveDraft(spaceId: UUID, draft: EntryDraft) {
        // commit, not apply: the draft must be on disk before the request leaves.
        preferences.edit().putString("draft.$spaceId", Json.encodeToString(EntryDraft.serializer(), draft)).commit()
    }

    override fun clearDraft(spaceId: UUID) {
        preferences.edit().remove("draft.$spaceId").apply()
    }

    override fun clear() {
        preferences.edit().clear().apply()
    }

    private companion object {
        const val OWNER = "owner"
    }
}
