package com.notreallyflash.pebble

import android.app.Application
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.DeviceStore
import com.notreallyflash.pebble.data.HttpBackend
import com.notreallyflash.pebble.data.KeystoreTokenStore
import com.notreallyflash.pebble.data.PreferencesDeviceStore
import com.notreallyflash.pebble.data.TokenStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow

/** What the app says once after an action, on the screen the user returns to. */
data class Flash(val message: String, val warning: String? = null)

/** The objects every screen shares. Built once per process, by hand: there are few of them. */
class AppContainer(
    val backend: Backend,
    val tokens: TokenStore,
    val device: DeviceStore,
    val sessionEnded: Flow<Unit>,
) {
    val flash = MutableStateFlow<Flash?>(null)
}

class PebbleApplication : Application() {
    val container: AppContainer by lazy {
        val tokens = KeystoreTokenStore(this)
        val backend = HttpBackend(BuildConfig.API_BASE_URL, tokens)
        AppContainer(backend, tokens, PreferencesDeviceStore(this), backend.sessionEnded)
    }
}
