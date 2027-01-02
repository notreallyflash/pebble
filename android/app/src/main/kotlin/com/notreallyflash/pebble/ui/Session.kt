package com.notreallyflash.pebble.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.AppContainer
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.data.Outcome
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Where the user is before any finance screen can be shown. */
sealed interface SessionState {
    /** Checking the stored session. */
    data object Starting : SessionState

    data object SignedOut : SessionState

    /** Signed in, but the server could not be asked who and what. */
    data class Unreachable(val problem: ApiProblem) : SessionState

    /** Signed in with no personal space yet: the currency has to be chosen first. */
    data object NeedsSpace : SessionState

    /** Signed in, in the personal space. */
    data class Ready(val space: SpaceView, val displayName: String?) : SessionState
}

/**
 * The session: signed out, being set up, or in the personal space. The first release works
 * in the personal space only; switching to a family space comes with the family screens.
 */
class SessionViewModel(
    private val container: AppContainer,
    private val io: CoroutineDispatcher = Dispatchers.IO,
) : ViewModel() {
    private val current = MutableStateFlow<SessionState>(SessionState.Starting)
    val state: StateFlow<SessionState> = current.asStateFlow()

    init {
        viewModelScope.launch {
            // The server ended the session. What the device remembers stays: an entry whose
            // outcome is unknown must still be sent under its key once the user is back.
            container.sessionEnded.collect { leave(forget = false) }
        }
        refresh()
    }

    /** Ask the server again: after signing in, after a failure, or when the space changed. */
    fun refresh() {
        viewModelScope.launch {
            // Reading the token decrypts it, which must not happen on the main thread.
            val signedIn = withContext(io) { container.tokens.token != null }
            if (!signedIn) {
                current.value = SessionState.SignedOut
                return@launch
            }
            if (current.value !is SessionState.Ready) current.value = SessionState.Starting
            current.value = load()
        }
    }

    fun signOut() {
        viewModelScope.launch {
            container.backend.signOut()
            leave(forget = true)
        }
    }

    private suspend fun leave(forget: Boolean) {
        if (forget) withContext(io) { container.device.clear() }
        container.flash.value = null
        current.value = SessionState.SignedOut
    }

    private suspend fun load(): SessionState {
        val spaces = when (val answer = container.backend.spaces()) {
            is Outcome.Done -> answer.value
            is Outcome.Refused -> return refused(answer.problem)
        }
        val personal = spaces.firstOrNull { it.type == SpaceView.Type.PERSONAL && !it.archived }
            ?: return SessionState.NeedsSpace
        // A personal space has one member for ever, so its ID is the account's alone: what
        // the device remembers is this account's from here on, and no one else's before.
        withContext(io) { container.device.claim(personal.id) }
        // The name only greets the user; the app works without it.
        val name = (container.backend.profile() as? Outcome.Done)?.value?.displayName
        return SessionState.Ready(personal, name?.takeIf { it.isNotBlank() })
    }

    private fun refused(problem: ApiProblem): SessionState =
        if (problem.kind == ApiProblem.Kind.SIGNED_OUT) SessionState.SignedOut else SessionState.Unreachable(problem)
}
