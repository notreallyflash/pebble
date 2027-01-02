package com.notreallyflash.pebble.ui.wallets

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.api.models.WalletView
import com.notreallyflash.pebble.format.Dates
import com.notreallyflash.pebble.format.Money
import com.notreallyflash.pebble.ui.components.ButtonVariant
import com.notreallyflash.pebble.ui.components.EmptyBlock
import com.notreallyflash.pebble.ui.components.LoadingBlock
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleCard
import com.notreallyflash.pebble.ui.components.ProblemBlock
import com.notreallyflash.pebble.ui.components.Status
import com.notreallyflash.pebble.ui.components.StatusBadge
import com.notreallyflash.pebble.ui.home.OverviewState
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/** The wallets of the space with their balances (P09). Editing a wallet is not built yet. */
@Composable
fun WalletsScreen(state: OverviewState, onRetry: () -> Unit, onAddWallet: () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = PebbleDimens.Space20)
            .padding(top = PebbleDimens.Space16, bottom = PebbleDimens.Space24),
        verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space16),
    ) {
        Text("Wallets", style = PebbleType.HeadingMd, color = PebbleColors.TextPrimary)
        if (state.problem != null) ProblemBlock(state.problem, onRetry)
        val wallets = state.wallets
        if (wallets == null) {
            if (state.loading) LoadingBlock()
            return@Column
        }
        val active = wallets.wallets.filter { !it.archived }
        if (active.isEmpty()) {
            EmptyBlock(
                title = "No wallets yet",
                explanation = "A wallet is where your money is: a bank account, cash, a card. Add one to start recording.",
                action = "Add wallet",
                onAction = onAddWallet,
            )
            return@Column
        }
        PebbleCard {
            Text("Total balance", style = PebbleType.LabelMedium, color = PebbleColors.TextSecondary)
            Text(
                Money.format(wallets.totalBalance, wallets.primaryCurrency),
                style = PebbleType.NumberMedium,
                color = PebbleColors.TextPrimary,
                modifier = Modifier.padding(top = PebbleDimens.Space4),
            )
        }
        for (wallet in active) WalletCard(wallet)
        PebbleButton(
            label = "Add wallet",
            onClick = onAddWallet,
            modifier = Modifier.fillMaxWidth(),
            variant = ButtonVariant.Secondary,
            icon = R.drawable.ic_plus,
        )
    }
}

@Composable
private fun WalletCard(wallet: WalletView) {
    PebbleCard {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space12),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    wallet.name,
                    style = PebbleType.BodyMedium,
                    color = PebbleColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    "Opened ${Dates.full(wallet.openingDate)} with ${Money.format(wallet.openingBalance, wallet.currency)}",
                    style = PebbleType.BodySmall,
                    color = PebbleColors.TextSecondary,
                )
            }
            Text(
                Money.format(wallet.balance, wallet.currency),
                style = PebbleType.NumberSmall,
                color = PebbleColors.TextPrimary,
                maxLines = 1,
            )
        }
        if (WalletView.Warnings.NEGATIVE_BALANCE in wallet.warnings) {
            StatusBadge(Status.Warning, "Below zero", modifier = Modifier.padding(top = PebbleDimens.Space8))
        }
    }
}
