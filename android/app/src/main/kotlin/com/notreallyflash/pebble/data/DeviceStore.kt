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

/** What this device remembers per space. None of it is sent anywhere. */
interface DeviceStore {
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
    }
}

class PreferencesDeviceStore(context: Context) : DeviceStore {
    private val preferences =
        context.applicationContext.getSharedPreferences("pebble.device", Context.MODE_PRIVATE)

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
}
