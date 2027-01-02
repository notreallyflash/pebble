package com.notreallyflash.pebble.ui.wallets

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.notreallyflash.pebble.format.Money
import com.notreallyflash.pebble.ui.components.DateField
import com.notreallyflash.pebble.ui.components.FormScreen
import com.notreallyflash.pebble.ui.components.Notice
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleInputField
import com.notreallyflash.pebble.ui.components.Status
import java.time.LocalDate

/** A new wallet (P11): its name, what it holds, and from which day. */
@Composable
fun CreateWalletScreen(
    viewModel: CreateWalletViewModel,
    spaceLabel: String,
    currency: String,
    onClose: () -> Unit,
    today: LocalDate = LocalDate.now(),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.created) {
        if (state.created) onClose()
    }
    FormScreen(
        title = "Add wallet",
        spaceLabel = spaceLabel,
        onClose = onClose,
        action = {
            PebbleButton(
                label = if (state.saving) "Adding…" else "Add wallet",
                onClick = viewModel::save,
                modifier = Modifier.fillMaxWidth(),
                enabled = state.saving || viewModel.canSave(state),
                loading = state.saving,
            )
        },
    ) {
        state.failure?.let { Notice(Status.Error, it) }
        PebbleInputField(
            label = "Name",
            value = state.name,
            onValueChange = viewModel::name,
            placeholder = "Everyday account",
            error = state.fieldErrors[WalletField.NAME],
            enabled = !state.saving,
            keyboardOptions = KeyboardOptions(
                capitalization = KeyboardCapitalization.Sentences,
                imeAction = ImeAction.Next,
            ),
        )
        PebbleInputField(
            label = "Opening balance",
            value = state.balance,
            onValueChange = viewModel::balance,
            prefix = Money.symbol(currency),
            placeholder = "0",
            helper = "What the wallet holds on its opening date. Enter 0 if it is empty.",
            error = viewModel.balanceError(state),
            enabled = !state.saving,
            numeric = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal, imeAction = ImeAction.Done),
        )
        DateField(
            label = "Opening date",
            date = state.date,
            latest = today,
            onDateChange = viewModel::date,
            helper = "Entries in this wallet cannot be dated before this day.",
            error = state.fieldErrors[WalletField.DATE],
            enabled = !state.saving,
        )
    }
}
