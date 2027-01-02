package com.notreallyflash.pebble.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.notreallyflash.pebble.R

/**
 * The semantic colour tokens of Pebble Visual Direction v2 (Figma, approved 2026-12-07).
 * Names follow the Figma variables: `text/primary` is [TextPrimary]. Light theme only; a dark
 * theme is not part of the approved direction.
 */
object PebbleColors {
    val TextPrimary = Color(0xFF1E1E1E)
    val TextSecondary = Color(0xFF5C6070)
    val TextBrand = Color(0xFF37347A)
    val TextOnBrand = Color(0xFFFFFFFF)
    val TextDisabled = Color(0xFF858A97)

    val BrandPrimary = Color(0xFF37347A)
    val BrandPrimaryPressed = Color(0xFF27245F)
    val BrandAccent = Color(0xFFFFB743)

    val SurfaceCanvas = Color(0xFFF7F7F3)
    val SurfaceCard = Color(0xFFFFFFFF)
    val SurfaceSubtle = Color(0xFFEEF0FF)
    val SurfaceDisabled = Color(0xFFE5E7EB)

    val BorderDefault = Color(0xFFE5E7EB)
    val BorderBrandSubtle = Color(0xFFC9CAEB)
    val BorderInput = Color(0xFF858A97)
    val BorderFocus = Color(0xFF2D6CDF)

    val IconDefault = Color(0xFF5C6070)
    val IconBrand = Color(0xFF37347A)

    val ActionLink = Color(0xFF2D6CDF)

    val StatusSuccess = Color(0xFF176B4B)
    val StatusSuccessSurface = Color(0xFFEAF5EF)
    val StatusWarning = Color(0xFF8A4B08)
    val StatusWarningSurface = Color(0xFFFFF4E5)
    val StatusDanger = Color(0xFFB42318)
    val StatusDangerSurface = Color(0xFFFDECEC)
}

/** Spacing, size and radius tokens (`space/16` is [Space16]). */
object PebbleDimens {
    val Space4 = 4.dp
    val Space8 = 8.dp
    val Space12 = 12.dp
    val Space16 = 16.dp
    val Space20 = 20.dp
    val Space24 = 24.dp

    val IconSize = 24.dp
    val TouchMin = 48.dp

    val RadiusMd = RoundedCornerShape(12.dp)
    val RadiusLg = RoundedCornerShape(16.dp)
    val RadiusXl = RoundedCornerShape(24.dp)
    val RadiusPill = RoundedCornerShape(percent = 50)
}

@OptIn(ExperimentalTextApi::class)
private fun manrope(weight: Int): Font = Font(
    resId = R.font.manrope,
    weight = FontWeight(weight),
    variationSettings = FontVariation.Settings(FontVariation.weight(weight)),
)

private val Manrope = FontFamily(manrope(500), manrope(600), manrope(700))
private val Poppins = FontFamily(Font(R.font.poppins_semibold, FontWeight.SemiBold))

private fun heading(size: Int, lineHeight: Int, letterSpacing: Double = 0.0) = TextStyle(
    fontFamily = Poppins,
    fontWeight = FontWeight.SemiBold,
    fontSize = size.sp,
    lineHeight = lineHeight.sp,
    letterSpacing = letterSpacing.sp,
)

private fun text(weight: Int, size: Int, lineHeight: Int) = TextStyle(
    fontFamily = Manrope,
    fontWeight = FontWeight(weight),
    fontSize = size.sp,
    lineHeight = lineHeight.sp,
)

/** Amounts line up in lists: tabular figures wherever a number style is used. */
private fun number(size: Int, lineHeight: Int, letterSpacing: Double = 0.0) =
    text(700, size, lineHeight).copy(fontFeatureSettings = "tnum", letterSpacing = letterSpacing.sp)

/** The text styles of Visual Direction v2: Poppins for headings, Manrope for the rest. */
object PebbleType {
    val HeadingXl = heading(28, 36, -0.5)
    val HeadingMd = heading(22, 30)
    val HeadingSm = heading(17, 24)

    val BodyMedium = text(600, 15, 22)
    val BodySmall = text(500, 13, 18)

    val LabelMedium = text(700, 14, 20)
    val LabelSmall = text(600, 12, 16)
    val LabelSmallStrong = text(700, 12, 16)

    val NumberLarge = number(34, 42, -0.34)
    val NumberMedium = number(20, 28)
    val NumberSmall = number(15, 22)
}

private val MaterialColours = lightColorScheme(
    primary = PebbleColors.BrandPrimary,
    onPrimary = PebbleColors.TextOnBrand,
    primaryContainer = PebbleColors.SurfaceSubtle,
    onPrimaryContainer = PebbleColors.TextBrand,
    secondary = PebbleColors.BrandPrimary,
    onSecondary = PebbleColors.TextOnBrand,
    secondaryContainer = PebbleColors.SurfaceSubtle,
    onSecondaryContainer = PebbleColors.TextBrand,
    background = PebbleColors.SurfaceCanvas,
    onBackground = PebbleColors.TextPrimary,
    surface = PebbleColors.SurfaceCard,
    onSurface = PebbleColors.TextPrimary,
    surfaceVariant = PebbleColors.SurfaceSubtle,
    onSurfaceVariant = PebbleColors.TextSecondary,
    surfaceContainer = PebbleColors.SurfaceCard,
    surfaceContainerHigh = PebbleColors.SurfaceCard,
    surfaceContainerHighest = PebbleColors.SurfaceSubtle,
    outline = PebbleColors.BorderInput,
    outlineVariant = PebbleColors.BorderDefault,
    error = PebbleColors.StatusDanger,
    onError = PebbleColors.TextOnBrand,
    errorContainer = PebbleColors.StatusDangerSurface,
    onErrorContainer = PebbleColors.StatusDanger,
)

/** Material components the app borrows (the date picker, menus) take Pebble's type too. */
private val MaterialType = Typography(
    headlineLarge = PebbleType.HeadingXl,
    headlineMedium = PebbleType.HeadingMd,
    headlineSmall = PebbleType.HeadingMd,
    titleLarge = PebbleType.HeadingMd,
    titleMedium = PebbleType.HeadingSm,
    titleSmall = PebbleType.LabelMedium,
    bodyLarge = PebbleType.BodyMedium,
    bodyMedium = PebbleType.BodyMedium,
    bodySmall = PebbleType.BodySmall,
    labelLarge = PebbleType.LabelMedium,
    labelMedium = PebbleType.LabelSmall,
    labelSmall = PebbleType.LabelSmall,
)

@Composable
fun PebbleTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = MaterialColours, typography = MaterialType, content = content)
}
