package com.notreallyflash.pebble.ui.components

import androidx.annotation.DrawableRes
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/*
 * The components of Pebble Visual Direction v2 (Figma page "Pebble — Visual Direction v2",
 * section Components), built from the same tokens. Each comment names its Figma component.
 */

enum class ButtonVariant { Primary, Secondary, Tertiary }

/**
 * Pebble / Button. While [loading], the label stays (the caller changes it to the action in
 * progress, such as "Saving…"), the leading icon becomes the progress mark, and the button
 * keeps its width and colour but ignores taps, so a second record cannot be submitted.
 */
@Composable
fun PebbleButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: ButtonVariant = ButtonVariant.Primary,
    enabled: Boolean = true,
    loading: Boolean = false,
    @DrawableRes icon: Int? = null,
) {
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val background = when {
        !enabled -> PebbleColors.SurfaceDisabled
        variant == ButtonVariant.Primary ->
            if (pressed) PebbleColors.BrandPrimaryPressed else PebbleColors.BrandPrimary
        variant == ButtonVariant.Secondary ->
            if (pressed) PebbleColors.SurfaceSubtle else PebbleColors.SurfaceCard
        else -> if (pressed) PebbleColors.SurfaceSubtle else Color.Transparent
    }
    val content = when {
        !enabled -> PebbleColors.TextDisabled
        variant == ButtonVariant.Primary -> PebbleColors.TextOnBrand
        else -> PebbleColors.TextBrand
    }
    val outline = if (variant == ButtonVariant.Secondary && enabled) {
        Modifier.border(1.dp, PebbleColors.BorderDefault, PebbleDimens.RadiusMd)
    } else {
        Modifier
    }
    Row(
        modifier = modifier
            .defaultMinSize(minHeight = PebbleDimens.TouchMin)
            .clip(PebbleDimens.RadiusMd)
            .background(background)
            .then(outline)
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled && !loading,
                role = Role.Button,
                onClick = onClick,
            )
            .padding(horizontal = PebbleDimens.Space20),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        val leading = if (loading) R.drawable.ic_progress else icon
        if (leading != null) {
            Icon(painterResource(leading), contentDescription = null, tint = content)
        }
        Text(label, style = PebbleType.LabelMedium, color = content, maxLines = 1)
    }
}

/**
 * Pebble / Input field: label, field, then a helper line or, when [error] is set, the error
 * with its icon. Default border `border/input`; focused 2 dp `border/focus`; error 2 dp
 * `status/danger`; disabled `surface/disabled`.
 */
@Composable
fun PebbleInputField(
    label: String,
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    prefix: String? = null,
    placeholder: String? = null,
    helper: String? = null,
    error: String? = null,
    enabled: Boolean = true,
    numeric: Boolean = false,
    singleLine: Boolean = true,
    keyboardOptions: KeyboardOptions = KeyboardOptions.Default,
    visualTransformation: VisualTransformation = VisualTransformation.None,
    focusRequester: FocusRequester? = null,
) {
    var focused by remember { mutableStateOf(false) }
    val borderColour = when {
        !enabled -> PebbleColors.BorderDefault
        error != null -> PebbleColors.StatusDanger
        focused -> PebbleColors.BorderFocus
        else -> PebbleColors.BorderInput
    }
    val borderWidth = if (enabled && (error != null || focused)) 2.dp else 1.dp
    val textColour = if (enabled) PebbleColors.TextPrimary else PebbleColors.TextDisabled
    val textStyle = (if (numeric) PebbleType.NumberSmall else PebbleType.BodyMedium).copy(color = textColour)
    val focus = if (focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier

    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space8)) {
        Text(
            label,
            style = PebbleType.LabelMedium,
            color = if (enabled) PebbleColors.TextPrimary else PebbleColors.TextSecondary,
        )
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier
                .fillMaxWidth()
                .then(focus)
                .onFocusChanged { focused = it.isFocused }
                .semantics { contentDescription = label },
            enabled = enabled,
            singleLine = singleLine,
            textStyle = textStyle,
            keyboardOptions = keyboardOptions,
            visualTransformation = visualTransformation,
            cursorBrush = SolidColor(PebbleColors.BrandPrimary),
            decorationBox = { field ->
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 52.dp)
                        .clip(PebbleDimens.RadiusMd)
                        .background(if (enabled) PebbleColors.SurfaceCard else PebbleColors.SurfaceDisabled)
                        .border(borderWidth, borderColour, PebbleDimens.RadiusMd)
                        .padding(horizontal = PebbleDimens.Space16, vertical = 14.dp),
                    horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (prefix != null) {
                        Text(
                            prefix,
                            style = PebbleType.BodyMedium,
                            color = if (enabled) PebbleColors.TextSecondary else PebbleColors.TextDisabled,
                        )
                    }
                    Box(modifier = Modifier.weight(1f)) {
                        if (value.isEmpty() && placeholder != null) {
                            Text(placeholder, style = textStyle, color = PebbleColors.TextDisabled)
                        }
                        field()
                    }
                }
            },
        )
        if (error != null) {
            FieldError(error)
        } else if (helper != null) {
            Text(helper, style = PebbleType.BodySmall, color = PebbleColors.TextSecondary)
        }
    }
}

/** The error line of an input field: the danger icon and the message, never colour alone. */
@Composable
fun FieldError(message: String, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            painterResource(R.drawable.ic_danger),
            contentDescription = "Error",
            tint = PebbleColors.StatusDanger,
        )
        Text(message, style = PebbleType.BodySmall, color = PebbleColors.StatusDanger)
    }
}

/** Pebble / Space chip: the active space and its currency, always visible. */
@Composable
fun SpaceChip(label: String, modifier: Modifier = Modifier) {
    Row(
        modifier = modifier
            .clip(PebbleDimens.RadiusPill)
            .background(PebbleColors.SurfaceSubtle)
            .padding(horizontal = PebbleDimens.Space12, vertical = PebbleDimens.Space4),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(R.drawable.ic_user), contentDescription = null, tint = PebbleColors.IconBrand)
        Text(label, style = PebbleType.LabelSmall, color = PebbleColors.TextBrand, maxLines = 1)
    }
}

enum class Status { Success, Warning, Error }

/** Pebble / Status badge: an icon and a label on the status surface. */
@Composable
fun StatusBadge(status: Status, label: String, modifier: Modifier = Modifier) {
    val (surface, colour, icon) = when (status) {
        Status.Success -> Triple(PebbleColors.StatusSuccessSurface, PebbleColors.StatusSuccess, R.drawable.ic_success)
        Status.Warning -> Triple(PebbleColors.StatusWarningSurface, PebbleColors.StatusWarning, R.drawable.ic_warning)
        Status.Error -> Triple(PebbleColors.StatusDangerSurface, PebbleColors.StatusDanger, R.drawable.ic_danger)
    }
    Row(
        modifier = modifier
            .clip(PebbleDimens.RadiusPill)
            .background(surface)
            .padding(start = PebbleDimens.Space8, end = PebbleDimens.Space12, top = PebbleDimens.Space4, bottom = PebbleDimens.Space4),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(icon), contentDescription = null, tint = colour)
        Text(label, style = PebbleType.LabelSmall, color = colour)
    }
}

/**
 * A message across the screen after an action: the status colours and icon of the status
 * badge on a card-radius surface, with the text free to wrap.
 */
@Composable
fun Notice(status: Status, message: String, modifier: Modifier = Modifier, onDismiss: (() -> Unit)? = null) {
    val (surface, colour, icon) = when (status) {
        Status.Success -> Triple(PebbleColors.StatusSuccessSurface, PebbleColors.StatusSuccess, R.drawable.ic_success)
        Status.Warning -> Triple(PebbleColors.StatusWarningSurface, PebbleColors.StatusWarning, R.drawable.ic_warning)
        Status.Error -> Triple(PebbleColors.StatusDangerSurface, PebbleColors.StatusDanger, R.drawable.ic_danger)
    }
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clip(PebbleDimens.RadiusMd)
            .background(surface)
            .padding(horizontal = PebbleDimens.Space12, vertical = PebbleDimens.Space8),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space8),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(painterResource(icon), contentDescription = null, tint = colour)
        Text(message, style = PebbleType.BodySmall, color = colour, modifier = Modifier.weight(1f))
        if (onDismiss != null) {
            Icon(
                painterResource(R.drawable.ic_close),
                contentDescription = "Dismiss",
                tint = colour,
                modifier = Modifier
                    .clip(CircleShape)
                    .clickable(role = Role.Button, onClick = onDismiss),
            )
        }
    }
}

/** A white card with the default border: the surface of lists and summaries. */
@Composable
fun PebbleCard(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(PebbleDimens.RadiusLg)
            .background(PebbleColors.SurfaceCard)
            .border(1.dp, PebbleColors.BorderDefault, PebbleDimens.RadiusLg)
            .padding(PebbleDimens.Space16),
        content = content,
    )
}

@Composable
fun SectionHeading(text: String, modifier: Modifier = Modifier) {
    Text(
        text,
        style = PebbleType.HeadingSm,
        color = PebbleColors.TextPrimary,
        modifier = modifier.semantics { heading() },
    )
}

@Composable
fun Divider(modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(1.dp).background(PebbleColors.BorderDefault))
}

/** The icon the design has for a category's `icon_key`, or `null` when it has none yet. */
@DrawableRes
fun categoryIcon(iconKey: String): Int? = when (iconKey) {
    "basket" -> R.drawable.ic_groceries
    "briefcase" -> R.drawable.ic_salary
    "home" -> R.drawable.ic_home
    "wallet" -> R.drawable.ic_wallet
    else -> null
}

/**
 * The 40 dp tile at the start of a transaction row. A category whose icon the design has not
 * drawn yet shows its initial instead of an invented picture.
 */
@Composable
fun CategoryTile(iconKey: String, name: String, income: Boolean, modifier: Modifier = Modifier) {
    val colour = if (income) PebbleColors.StatusSuccess else PebbleColors.IconBrand
    Box(
        modifier = modifier
            .size(40.dp)
            .clip(PebbleDimens.RadiusMd)
            .background(if (income) PebbleColors.StatusSuccessSurface else PebbleColors.SurfaceSubtle),
        contentAlignment = Alignment.Center,
    ) {
        val icon = categoryIcon(iconKey)
        if (icon != null) {
            Icon(painterResource(icon), contentDescription = null, tint = colour)
        } else {
            Text(
                name.trim().take(1).uppercase(),
                style = PebbleType.LabelMedium,
                color = colour,
            )
        }
    }
}

/**
 * Pebble / Transaction row. An expense carries a minus sign and a neutral amount; income a
 * plus sign and the success colour, so the two never differ by colour alone.
 */
@Composable
fun TransactionRow(
    title: String,
    subtitle: String,
    amount: String,
    income: Boolean,
    iconKey: String,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .padding(vertical = PebbleDimens.Space12),
        horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space12),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CategoryTile(iconKey = iconKey, name = title, income = income)
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(
                title,
                style = PebbleType.BodyMedium,
                color = PebbleColors.TextPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                subtitle,
                style = PebbleType.BodySmall,
                color = PebbleColors.TextSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Text(
            amount,
            style = PebbleType.NumberSmall,
            color = if (income) PebbleColors.StatusSuccess else PebbleColors.TextPrimary,
            textAlign = TextAlign.End,
            maxLines = 1,
        )
    }
}

enum class Destination(val label: String, @DrawableRes val icon: Int) {
    Home("Home", R.drawable.ic_home),
    Activity("Activity", R.drawable.ic_activity),
    Wallets("Wallets", R.drawable.ic_wallet),
}

/**
 * Pebble / Bottom navigation. The design has a fourth destination, Insights; it is left out
 * until there is something behind it.
 */
@Composable
fun PebbleBottomNavigation(current: Destination, onSelect: (Destination) -> Unit, modifier: Modifier = Modifier) {
    Column(modifier = modifier.fillMaxWidth().background(PebbleColors.SurfaceCard)) {
        Divider()
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(80.dp)
                .padding(start = PebbleDimens.Space8, end = PebbleDimens.Space8, bottom = PebbleDimens.Space8),
        ) {
            for (destination in Destination.entries) {
                val active = destination == current
                Column(
                    modifier = Modifier
                        .weight(1f)
                        .clickable(
                            interactionSource = remember { MutableInteractionSource() },
                            indication = null,
                            role = Role.Tab,
                            onClick = { onSelect(destination) },
                        )
                        .semantics { selected = active }
                        .padding(vertical = PebbleDimens.Space12),
                    verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(
                        modifier = Modifier
                            .width(56.dp)
                            .height(32.dp)
                            .clip(PebbleDimens.RadiusPill)
                            .background(if (active) PebbleColors.SurfaceSubtle else Color.Transparent),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            painterResource(destination.icon),
                            contentDescription = null,
                            tint = if (active) PebbleColors.IconBrand else PebbleColors.IconDefault,
                        )
                    }
                    Text(
                        destination.label,
                        style = if (active) PebbleType.LabelSmallStrong else PebbleType.LabelSmall,
                        color = if (active) PebbleColors.TextBrand else PebbleColors.TextSecondary,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}
