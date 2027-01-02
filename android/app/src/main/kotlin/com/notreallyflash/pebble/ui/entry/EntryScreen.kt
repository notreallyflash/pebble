package com.notreallyflash.pebble.ui.entry

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.api.models.CategoryView
import com.notreallyflash.pebble.api.models.WalletView
import com.notreallyflash.pebble.format.Money
import com.notreallyflash.pebble.ui.components.CategoryTile
import com.notreallyflash.pebble.ui.components.DateField
import com.notreallyflash.pebble.ui.components.FieldError
import com.notreallyflash.pebble.ui.components.FormScreen
import com.notreallyflash.pebble.ui.components.LoadingBlock
import com.notreallyflash.pebble.ui.components.Notice
import com.notreallyflash.pebble.ui.components.PebbleButton
import com.notreallyflash.pebble.ui.components.PebbleInputField
import com.notreallyflash.pebble.ui.components.ProblemBlock
import com.notreallyflash.pebble.ui.components.Status
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType
import java.time.LocalDate
import java.util.UUID

/**
 * Quick entry of an income or an expense (P07, flow F2): type, amount, category, wallet,
 * date and an optional note. Expense is the default type; the amount has the focus and the
 * number pad; the wallet and the date are filled in where the rules allow.
 */
@Composable
fun EntryScreen(
    viewModel: EntryViewModel,
    spaceLabel: String,
    currency: String,
    onClose: () -> Unit,
    today: LocalDate = LocalDate.now(),
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    LaunchedEffect(state.saved) {
        if (state.saved) onClose()
    }
    FormScreen(
        title = "Add transaction",
        spaceLabel = spaceLabel,
        onClose = onClose,
        action = {
            PebbleButton(
                label = if (state.saving) "Saving…" else "Save",
                onClick = viewModel::save,
                modifier = Modifier.fillMaxWidth(),
                enabled = state.saving || viewModel.canSave(state),
                loading = state.saving,
            )
        },
    ) {
        val loadProblem = state.loadProblem
        if (loadProblem != null) {
            ProblemBlock(loadProblem, viewModel::load)
            return@FormScreen
        }
        if (state.loading && state.wallets.isEmpty()) {
            LoadingBlock()
            return@FormScreen
        }
        if (state.restored) {
            Notice(Status.Warning, "This entry was not saved last time. Check it and save it again; it will not be recorded twice.")
        }
        state.failure?.let { Notice(Status.Error, it) }

        TypeSelector(income = state.income, enabled = !state.saving, onChange = viewModel::income)

        val amountFocus = remember { FocusRequester() }
        LaunchedEffect(Unit) {
            if (state.amount.isEmpty()) amountFocus.requestFocus()
        }
        PebbleInputField(
            label = "Amount",
            value = state.amount,
            onValueChange = viewModel::amount,
            prefix = Money.symbol(currency),
            placeholder = "0",
            helper = "Recorded in $spaceLabel.",
            error = viewModel.amountError(state),
            enabled = !state.saving,
            numeric = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal, imeAction = ImeAction.Done),
            focusRequester = amountFocus,
        )

        CategoryPicker(
            categories = state.categories,
            income = state.income,
            chosen = state.categoryId,
            error = state.fieldErrors[EntryField.CATEGORY],
            enabled = !state.saving,
            onChoose = viewModel::category,
        )

        WalletPicker(
            wallets = state.wallets,
            currency = currency,
            chosen = state.walletId,
            error = state.fieldErrors[EntryField.WALLET],
            enabled = !state.saving,
            onChoose = viewModel::wallet,
        )

        DateField(
            label = "Date",
            date = state.date,
            latest = today,
            onDateChange = viewModel::date,
            error = state.fieldErrors[EntryField.DATE],
            enabled = !state.saving,
        )

        PebbleInputField(
            label = "Note (optional)",
            value = state.note,
            onValueChange = viewModel::note,
            error = state.fieldErrors[EntryField.NOTE],
            enabled = !state.saving,
            keyboardOptions = KeyboardOptions(
                capitalization = KeyboardCapitalization.Sentences,
                imeAction = ImeAction.Done,
            ),
        )
    }
}

/** Expense or income: each option has its own icon and word, and the chosen one a border. */
@Composable
private fun TypeSelector(income: Boolean, enabled: Boolean, onChange: (Boolean) -> Unit) {
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space12)) {
        Choice("Expense", R.drawable.ic_expense, chosen = !income, enabled = enabled) { onChange(false) }
        Choice("Income", R.drawable.ic_income, chosen = income, enabled = enabled) { onChange(true) }
    }
}

@Composable
private fun RowScope.Choice(
    label: String,
    @DrawableRes icon: Int,
    chosen: Boolean,
    enabled: Boolean,
    onChoose: () -> Unit,
) {
    val colour = if (chosen) PebbleColors.TextBrand else PebbleColors.TextSecondary
    Row(
        modifier = Modifier
            .weight(1f)
            .heightIn(min = PebbleDimens.TouchMin)
            .clip(PebbleDimens.RadiusMd)
            .background(if (chosen) PebbleColors.SurfaceSubtle else PebbleColors.SurfaceCard)
            .border(
                if (chosen) 2.dp else 1.dp,
                if (chosen) PebbleColors.BrandPrimary else PebbleColors.BorderDefault,
                PebbleDimens.RadiusMd,
            )
            .clickable(enabled = enabled, role = Role.RadioButton, onClick = onChoose)
            .semantics { selected = chosen }
            .padding(horizontal = PebbleDimens.Space12),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(icon), contentDescription = null, tint = colour)
        Text(label, style = PebbleType.LabelMedium, color = colour)
    }
}

/** The categories of the chosen type, two to a row, in the server's order (recent first). */
@Composable
private fun CategoryPicker(
    categories: List<CategoryView>,
    income: Boolean,
    chosen: UUID?,
    error: String?,
    enabled: Boolean,
    onChoose: (UUID) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
        Text("Category", style = PebbleType.LabelMedium, color = PebbleColors.TextPrimary)
        if (categories.isEmpty()) {
            Text(
                if (income) "This space has no income categories." else "This space has no expense categories.",
                style = PebbleType.BodySmall,
                color = PebbleColors.TextSecondary,
            )
        }
        for (pair in categories.chunked(2)) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
                for (category in pair) {
                    CategoryOption(category, income, chosen = category.id == chosen, enabled = enabled) {
                        onChoose(category.id)
                    }
                }
                if (pair.size == 1) Spacer(Modifier.weight(1f))
            }
        }
        if (error != null) {
            FieldError(error)
        } else if (chosen == null && categories.isNotEmpty()) {
            Text("Choose a category.", style = PebbleType.BodySmall, color = PebbleColors.TextSecondary)
        }
    }
}

@Composable
private fun RowScope.CategoryOption(
    category: CategoryView,
    income: Boolean,
    chosen: Boolean,
    enabled: Boolean,
    onChoose: () -> Unit,
) {
    Row(
        modifier = Modifier
            .weight(1f)
            .heightIn(min = 56.dp)
            .clip(PebbleDimens.RadiusMd)
            .background(if (chosen) PebbleColors.SurfaceSubtle else PebbleColors.SurfaceCard)
            .border(
                if (chosen) 2.dp else 1.dp,
                if (chosen) PebbleColors.BrandPrimary else PebbleColors.BorderDefault,
                PebbleDimens.RadiusMd,
            )
            .clickable(enabled = enabled, role = Role.RadioButton, onClick = onChoose)
            .semantics { selected = chosen }
            .padding(PebbleDimens.Space8),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CategoryTile(iconKey = category.iconKey, name = category.name, income = income)
        Text(
            category.name,
            style = PebbleType.BodySmall,
            color = if (chosen) PebbleColors.TextBrand else PebbleColors.TextPrimary,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
    }
}

/**
 * The wallet the entry belongs to. With one wallet there is nothing to choose; with several,
 * the one last used here is marked, and if none was, the user has to pick.
 */
@Composable
private fun WalletPicker(
    wallets: List<WalletView>,
    currency: String,
    chosen: UUID?,
    error: String?,
    enabled: Boolean,
    onChoose: (UUID) -> Unit,
) {
    Column(verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
        Text("Wallet", style = PebbleType.LabelMedium, color = PebbleColors.TextPrimary)
        for (wallet in wallets) {
            val selected = wallet.id == chosen
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 52.dp)
                    .clip(PebbleDimens.RadiusMd)
                    .background(if (selected) PebbleColors.SurfaceSubtle else PebbleColors.SurfaceCard)
                    .border(
                        if (selected) 2.dp else 1.dp,
                        if (selected) PebbleColors.BrandPrimary else PebbleColors.BorderDefault,
                        PebbleDimens.RadiusMd,
                    )
                    .clickable(enabled = enabled, role = Role.RadioButton) { onChoose(wallet.id) }
                    .semantics { this.selected = selected }
                    .padding(horizontal = PebbleDimens.Space16, vertical = PebbleDimens.Space8),
                horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space12),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    painterResource(R.drawable.ic_wallet),
                    contentDescription = null,
                    tint = if (selected) PebbleColors.IconBrand else PebbleColors.IconDefault,
                )
                Text(
                    wallet.name,
                    style = PebbleType.BodyMedium,
                    color = if (selected) PebbleColors.TextBrand else PebbleColors.TextPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    Money.format(wallet.balance, currency),
                    style = PebbleType.NumberSmall,
                    color = if (selected) PebbleColors.TextBrand else PebbleColors.TextSecondary,
                    maxLines = 1,
                )
                if (selected) {
                    Icon(painterResource(R.drawable.ic_success), contentDescription = "Chosen", tint = PebbleColors.IconBrand)
                }
            }
        }
        if (error != null) {
            FieldError(error)
        } else if (chosen == null && wallets.size > 1) {
            Text("Choose a wallet.", style = PebbleType.BodySmall, color = PebbleColors.TextSecondary)
        }
    }
}
