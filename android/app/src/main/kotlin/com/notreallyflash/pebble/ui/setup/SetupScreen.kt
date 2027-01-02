package com.notreallyflash.pebble.ui.setup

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
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.notreallyflash.pebble.ui.components.ButtonVariant
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleInputField
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/** The one question before the personal space exists: which currency it keeps its money in. */
@Composable
fun SetupScreen(viewModel: SetupViewModel, onOpened: () -> Unit, onSignOut: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.opened) {
        if (state.opened) {
            onOpened()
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
        Text("Choose your currency", style = PebbleType.HeadingXl, color = PebbleColors.TextPrimary)
        Text(
            "Your personal space keeps every amount in one currency. You can change it until you add your first wallet; after that it is fixed.",
            style = PebbleType.BodySmall,
            color = PebbleColors.TextSecondary,
        )
        PebbleInputField(
            label = "Currency code",
            value = state.currency,
            onValueChange = viewModel::currency,
            placeholder = "EUR",
            helper = "Three letters, such as EUR, USD or INR.",
            error = state.failure,
            enabled = !state.working,
            keyboardOptions = KeyboardOptions(
                capitalization = KeyboardCapitalization.Characters,
                autoCorrectEnabled = false,
                imeAction = ImeAction.Done,
            ),
        )
        PebbleButton(
            label = if (state.working) "Setting up…" else "Continue",
            onClick = viewModel::submit,
            modifier = Modifier.fillMaxWidth(),
            enabled = state.working || state.canSubmit,
            loading = state.working,
        )
        PebbleButton(
            label = "Sign out",
            onClick = onSignOut,
            modifier = Modifier.fillMaxWidth(),
            variant = ButtonVariant.Tertiary,
        )
    }
}
