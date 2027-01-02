package com.notreallyflash.pebble.ui.activity

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.ui.components.Divider
import com.notreallyflash.pebble.ui.components.EmptyBlock
import com.notreallyflash.pebble.ui.components.LoadingBlock
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.ProblemBlock
import com.notreallyflash.pebble.ui.home.OverviewState
import com.notreallyflash.pebble.ui.home.OverviewViewModel
import com.notreallyflash.pebble.ui.home.TransactionLine
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType
import java.time.LocalDate

/**
 * The most recent income and expenses of the space, newest first. Search, filters, and
 * opening a record to review or change it are not built yet.
 */
@Composable
fun ActivityScreen(
    state: OverviewState,
    onRetry: () -> Unit,
    onAddTransaction: () -> Unit,
    onAddWallet: () -> Unit,
    today: LocalDate = LocalDate.now(),
) {
    val recent = state.recent
    val wallets = state.wallets
    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(horizontal = PebbleDimens.Space20),
        verticalArrangement = Arrangement.Top,
    ) {
        item {
            Column(
                modifier = Modifier.fillMaxWidth().padding(top = PebbleDimens.Space16, bottom = PebbleDimens.Space16),
                verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space16),
            ) {
                Text("Activity", style = PebbleType.HeadingMd, color = PebbleColors.TextPrimary)
                if (state.problem != null) ProblemBlock(state.problem, onRetry)
                if (recent == null || wallets == null) {
                    if (state.loading) LoadingBlock()
                } else if (wallets.wallets.none { !it.archived }) {
                    EmptyBlock(
                        title = "No wallets yet",
                        explanation = "Add a wallet first. Income and expenses are recorded against a wallet.",
                        action = "Add wallet",
                        onAction = onAddWallet,
                    )
                } else {
                    PebbleButton(
                        label = "Add transaction",
                        onClick = onAddTransaction,
                        modifier = Modifier.fillMaxWidth(),
                        icon = R.drawable.ic_plus,
                    )
                    if (recent.isEmpty()) {
                        EmptyBlock(
                            title = "Nothing recorded yet",
                            explanation = "Your income and expenses will appear here, newest first.",
                        )
                    } else if (recent.size >= OverviewViewModel.RECENT_LIMIT) {
                        Text(
                            "Showing the ${OverviewViewModel.RECENT_LIMIT} most recent entries.",
                            style = PebbleType.BodySmall,
                            color = PebbleColors.TextSecondary,
                        )
                    }
                }
            }
        }
        if (recent != null && wallets != null) {
            itemsIndexed(recent, key = { _, transaction -> transaction.id.toString() }) { index, transaction ->
                if (index > 0) Divider()
                TransactionLine(transaction, wallets.primaryCurrency, today)
            }
            item { Column(Modifier.padding(bottom = PebbleDimens.Space24)) {} }
        }
    }
}
