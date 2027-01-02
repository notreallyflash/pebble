package com.notreallyflash.pebble.ui.signin

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.notreallyflash.pebble.ui.components.Notice
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleInputField
import com.notreallyflash.pebble.ui.components.Status
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/** Sign in with an existing account (P03). Creating an account is not in the app yet. */
@Composable
fun SignInScreen(viewModel: SignInViewModel, onSignedIn: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.signedIn) {
        if (state.signedIn) {
            onSignedIn()
            viewModel.handled()
        }
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = PebbleDimens.Space20, vertical = PebbleDimens.Space24),
        verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space16),
    ) {
        Text("Sign in to Pebble", style = PebbleType.HeadingXl, color = PebbleColors.TextPrimary)
        Text(
            "Use the email address and password of your Pebble account.",
            style = PebbleType.BodySmall,
            color = PebbleColors.TextSecondary,
        )
        PebbleInputField(
            label = "Email address",
            value = state.email,
            onValueChange = viewModel::email,
            enabled = !state.working,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next),
        )
        PebbleInputField(
            label = "Password",
            value = state.password,
            onValueChange = viewModel::password,
            enabled = !state.working,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
            visualTransformation = PasswordVisualTransformation(),
        )
        state.failure?.let { Notice(Status.Error, it) }
        PebbleButton(
            label = if (state.working) "Signing in…" else "Sign in",
            onClick = viewModel::submit,
            modifier = Modifier.fillMaxWidth(),
            enabled = state.working || state.canSubmit,
            loading = state.working,
        )
    }
}
