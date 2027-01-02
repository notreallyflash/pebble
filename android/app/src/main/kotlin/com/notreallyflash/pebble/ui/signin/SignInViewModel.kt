package com.notreallyflash.pebble.ui.signin

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.notreallyflash.pebble.data.Backend
import com.notreallyflash.pebble.data.Outcome
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class SignInState(
    val email: String = "",
    val password: String = "",
    val working: Boolean = false,
    val failure: String? = null,
    val signedIn: Boolean = false,
) {
    val canSubmit: Boolean get() = email.isNotBlank() && password.isNotEmpty() && !working
}

class SignInViewModel(private val backend: Backend) : ViewModel() {
    private val current = MutableStateFlow(SignInState())
    val state: StateFlow<SignInState> = current.asStateFlow()

    fun email(value: String) = current.update { it.copy(email = value, failure = null) }

    fun password(value: String) = current.update { it.copy(password = value, failure = null) }

    /** The screen has acted on [SignInState.signedIn]; the form starts clean next time. */
    fun handled() {
        current.value = SignInState()
    }

    fun submit() {
        val form = current.value
        if (!form.canSubmit) return
        current.update { it.copy(working = true, failure = null) }
        viewModelScope.launch {
            when (val answer = backend.signIn(form.email.trim(), form.password)) {
                // The password is not kept once the server has answered.
                is Outcome.Done -> current.update { it.copy(working = false, password = "", signedIn = true) }
                is Outcome.Refused -> current.update {
                    it.copy(working = false, failure = answer.problem.message("Could not sign in."))
                }
            }
        }
    }
}
