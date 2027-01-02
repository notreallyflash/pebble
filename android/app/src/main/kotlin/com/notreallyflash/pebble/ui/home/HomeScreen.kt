package com.notreallyflash.pebble.ui.home

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.api.models.RecentTransaction
import com.notreallyflash.pebble.api.models.SpaceView
import com.notreallyflash.pebble.api.models.WalletList
import com.notreallyflash.pebble.api.models.WalletView
import com.notreallyflash.pebble.format.Dates
import com.notreallyflash.pebble.format.Money
import com.notreallyflash.pebble.ui.components.Divider
import com.notreallyflash.pebble.ui.components.EmptyBlock
import com.notreallyflash.pebble.ui.components.LoadingBlock
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleCard
import com.notreallyflash.pebble.ui.components.ProblemBlock
import com.notreallyflash.pebble.ui.components.SectionHeading
import com.notreallyflash.pebble.ui.components.SpaceChip
import com.notreallyflash.pebble.ui.components.Status
import com.notreallyflash.pebble.ui.components.StatusBadge
import com.notreallyflash.pebble.ui.components.TransactionRow
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType
import java.time.LocalDate
import java.time.LocalTime

/** How many transactions the overview shows before "See all". */
private const val RECENT_ON_HOME = 5

/**
 * The personal overview (P05), after the approved Android pilot: greeting and space, the
 * balance card with its wallet split, the add action, and recent activity. The month's
 * income and spending cards and the Transfer action of the pilot are not here yet: the
 * server has no monthly summary and no transfers to show.
 */
@Composable
fun HomeScreen(
    space: SpaceView,
    displayName: String?,
    state: OverviewState,
    onRetry: () -> Unit,
    onAddTransaction: () -> Unit,
    onAddWallet: () -> Unit,
    onSeeAll: () -> Unit,
    onSignOut: () -> Unit,
    today: LocalDate = LocalDate.now(),
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = PebbleDimens.Space20)
            .padding(top = PebbleDimens.Space16, bottom = PebbleDimens.Space24),
        verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space16),
    ) {
        Header(space, displayName, onSignOut)
        val wallets = state.wallets
        val recent = state.recent
        if (state.problem != null) {
            ProblemBlock(state.problem, onRetry)
        }
        if (wallets == null || recent == null) {
            if (state.loading) LoadingBlock()
            return@Column
        }
        val active = wallets.wallets.filter { !it.archived }
        if (active.isEmpty()) {
            EmptyBlock(
                title = "Add your first wallet",
                explanation = "A wallet is where your money is: a bank account, cash, a card. Income and expenses are recorded against it.",
                action = "Add wallet",
                onAction = onAddWallet,
            )
            return@Column
        }
        BalanceCard(wallets, active)
        PebbleButton(
            label = "Add transaction",
            onClick = onAddTransaction,
            modifier = Modifier.fillMaxWidth(),
            icon = R.drawable.ic_plus,
        )
        RecentActivity(recent, wallets.primaryCurrency, today, onSeeAll)
    }
}

@Composable
private fun Header(space: SpaceView, displayName: String?, onSignOut: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space12),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
            Text(
                greeting(displayName, LocalTime.now()),
                style = PebbleType.HeadingMd,
                color = PebbleColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            SpaceChip(spaceLabel(space))
        }
        Box {
            Box(
                modifier = Modifier
                    .size(PebbleDimens.TouchMin)
                    .clip(CircleShape)
                    .background(PebbleColors.SurfaceSubtle)
                    .clickable(role = Role.Button, onClickLabel = "Account") { menu = true },
                contentAlignment = Alignment.Center,
            ) {
                val initial = displayName?.trim()?.take(1)?.uppercase()
                if (initial.isNullOrEmpty()) {
                    Icon(painterResource(R.drawable.ic_user), contentDescription = "Account", tint = PebbleColors.IconBrand)
                } else {
                    Text(initial, style = PebbleType.HeadingSm, color = PebbleColors.TextBrand)
                }
            }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                DropdownMenuItem(
                    text = { Text("Sign out", style = PebbleType.BodyMedium) },
                    onClick = {
                        menu = false
                        onSignOut()
                    },
                )
            }
        }
    }
}

/** The light balance card of the pilot: the total, then each wallet's share of it. */
@Composable
private fun BalanceCard(wallets: WalletList, active: List<WalletView>) {
    val currency = wallets.primaryCurrency
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(PebbleDimens.RadiusXl)
            .background(PebbleColors.SurfaceSubtle)
            .border(1.dp, PebbleColors.BorderBrandSubtle, PebbleDimens.RadiusXl)
            .padding(horizontal = PebbleDimens.Space24, vertical = PebbleDimens.Space20),
        verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
    ) {
        Row(
            horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(8.dp).clip(CircleShape).background(PebbleColors.BrandAccent))
            Text("Total balance", style = PebbleType.LabelMedium, color = PebbleColors.TextSecondary)
        }
        Text(
            Money.format(wallets.totalBalance, currency),
            style = PebbleType.NumberLarge,
            color = PebbleColors.TextBrand,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        // Below zero is said in words and with the warning mark, never by turning the figure red.
        if (active.any { WalletView.Warnings.NEGATIVE_BALANCE in it.warnings }) {
            StatusBadge(Status.Warning, "A wallet is below zero")
        }
        // Two wallets share the width, as in the pilot; more scroll sideways.
        val split = Modifier.fillMaxWidth().padding(top = PebbleDimens.Space8)
        val gap = Arrangement.spacedBy(PebbleDimens.Space16)
        if (active.size <= 2) {
            Row(modifier = split, horizontalArrangement = gap) {
                for (wallet in active) WalletShare(wallet, currency, Modifier.weight(1f))
            }
        } else {
            Row(modifier = split.horizontalScroll(rememberScrollState()), horizontalArrangement = gap) {
                for (wallet in active) WalletShare(wallet, currency, Modifier.widthIn(min = 120.dp, max = 200.dp))
            }
        }
    }
}

@Composable
private fun RowScope.WalletShare(wallet: WalletView, currency: String, modifier: Modifier) {
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(
            wallet.name,
            style = PebbleType.BodySmall,
            color = PebbleColors.TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            Money.format(wallet.balance, currency),
            style = PebbleType.NumberSmall,
            color = PebbleColors.TextBrand,
            maxLines = 1,
        )
    }
}

@Composable
private fun RecentActivity(recent: List<RecentTransaction>, currency: String, today: LocalDate, onSeeAll: () -> Unit) {
    PebbleCard {
        Row(
            modifier = Modifier.fillMaxWidth().padding(bottom = PebbleDimens.Space4),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            SectionHeading("Recent activity")
            if (recent.size > RECENT_ON_HOME) {
                Text(
                    "See all",
                    style = PebbleType.LabelMedium,
                    color = PebbleColors.ActionLink,
                    modifier = Modifier.clickable(role = Role.Button, onClick = onSeeAll),
                )
            }
        }
        if (recent.isEmpty()) {
            Text(
                "Nothing recorded yet. Your income and expenses will appear here.",
                style = PebbleType.BodySmall,
                color = PebbleColors.TextSecondary,
                modifier = Modifier.padding(vertical = PebbleDimens.Space12),
            )
        }
        recent.take(RECENT_ON_HOME).forEachIndexed { index, transaction ->
            if (index > 0) Divider()
            TransactionLine(transaction, currency, today)
        }
    }
}

/** One recorded income or expense as a row: category, day and wallet, signed amount. */
@Composable
fun TransactionLine(transaction: RecentTransaction, currency: String, today: LocalDate) {
    val income = transaction.type == RecentTransaction.Type.INCOME
    TransactionRow(
        title = transaction.categoryName,
        subtitle = Dates.relative(transaction.occurredOn, today) + " · " + transaction.walletName,
        amount = Money.signed(transaction.amount, currency, income),
        income = income,
        iconKey = transaction.categoryIconKey,
    )
}

internal fun greeting(displayName: String?, time: LocalTime): String {
    val part = when (time.hour) {
        in 5..11 -> "Good morning"
        in 12..17 -> "Good afternoon"
        else -> "Good evening"
    }
    val name = displayName?.trim().orEmpty()
    return if (name.isEmpty()) part else "$part, $name"
}

internal fun spaceLabel(space: SpaceView): String {
    val name = if (space.type == SpaceView.Type.PERSONAL) "Personal" else space.name
    return "$name · ${space.primaryCurrency}"
}
