package com.notreallyflash.pebble.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.security.ProviderException
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Where the opaque session token lives between launches. `null` means signed out. */
interface TokenStore {
    var token: String?
}

/** For tests and previews: the token lives only as long as the object. */
class MemoryTokenStore(@Volatile override var token: String? = null) : TokenStore

/**
 * The token encrypted with AES-256-GCM under a key that never leaves the Android Keystore.
 * Only the ciphertext is written to the app's private preferences, and the app is excluded
 * from backup and device transfer (AndroidManifest.xml), so the token stays on this device.
 * If the key is lost (for example after a restore), the stored value is unreadable and the
 * user simply signs in again. If the Keystore fails while a token is being stored, the token
 * is kept in memory only: the session works until the app is closed, and nothing is written
 * unencrypted.
 */
class KeystoreTokenStore(context: Context) : TokenStore {
    private val preferences =
        context.applicationContext.getSharedPreferences("pebble.session", Context.MODE_PRIVATE)
    private val lock = Any()
    private var loaded = false
    private var cached: String? = null

    override var token: String?
        get() = synchronized(lock) {
            if (!loaded) {
                cached = read()
                loaded = true
            }
            cached
        }
        set(value) = synchronized(lock) {
            cached = value
            loaded = true
            write(value)
        }

    private fun read(): String? {
        val stored = preferences.getString(KEY, null) ?: return null
        return try {
            val (iv, ciphertext) = stored.split(':', limit = 2).map { Base64.decode(it, Base64.NO_WRAP) }
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(TAG_BITS, iv))
            String(cipher.doFinal(ciphertext), Charsets.UTF_8)
        } catch (_: GeneralSecurityException) {
            forget()
        } catch (_: ProviderException) {
            forget()
        } catch (_: IllegalArgumentException) {
            forget()
        } catch (_: IndexOutOfBoundsException) {
            forget()
        }
    }

    private fun write(value: String?) {
        if (value == null) {
            forget()
            return
        }
        try {
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.ENCRYPT_MODE, key())
            val ciphertext = cipher.doFinal(value.toByteArray(Charsets.UTF_8))
            val stored = encode(cipher.iv) + ":" + encode(ciphertext)
            preferences.edit().putString(KEY, stored).apply()
        } catch (_: GeneralSecurityException) {
            forget()
        } catch (_: ProviderException) {
            forget()
        }
    }

    private fun forget(): String? {
        preferences.edit().remove(KEY).apply()
        return null
    }

    private fun encode(bytes: ByteArray): String = Base64.encodeToString(bytes, Base64.NO_WRAP)

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(KEYSTORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val KEYSTORE = "AndroidKeyStore"
        const val ALIAS = "pebble.session.v1"
        const val KEY = "token"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val TAG_BITS = 128
    }
}
