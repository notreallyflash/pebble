package com.notreallyflash.pebble.ui.components

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import com.notreallyflash.pebble.data.ApiProblem
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/** Nothing to show yet: the first load of a screen. */
@Composable
fun LoadingBlock(modifier: Modifier = Modifier) {
    Box(
        modifier = modifier.fillMaxWidth().padding(vertical = PebbleDimens.Space24),
        contentAlignment = Alignment.Center,
    ) {
        CircularProgressIndicator(
            color = PebbleColors.BrandPrimary,
            modifier = Modifier.semantics { contentDescription = "Loading" },
        )
    }
}

/** A load that failed, with what happened and a way to try again. */
@Composable
fun ProblemBlock(problem: ApiProblem, onRetry: () -> Unit, modifier: Modifier = Modifier) {
    PebbleCard(modifier = modifier) {
        Text(
            problem.message("This could not be loaded."),
            style = PebbleType.BodyMedium,
            color = PebbleColors.TextPrimary,
        )
        PebbleButton(
            label = "Try again",
            onClick = onRetry,
            modifier = Modifier.padding(top = PebbleDimens.Space12),
            variant = ButtonVariant.Secondary,
        )
    }
}

/** An empty list: what is missing and, where there is one, the action that fills it. */
@Composable
fun EmptyBlock(
    title: String,
    explanation: String,
    modifier: Modifier = Modifier,
    action: String? = null,
    onAction: () -> Unit = {},
) {
    PebbleCard(modifier = modifier) {
        SectionHeading(title)
        Text(
            explanation,
            style = PebbleType.BodySmall,
            color = PebbleColors.TextSecondary,
            modifier = Modifier.padding(top = PebbleDimens.Space4),
        )
        if (action != null) {
            PebbleButton(
                label = action,
                onClick = onAction,
                modifier = Modifier.fillMaxWidth().padding(top = PebbleDimens.Space16),
            )
        }
    }
}

/** The gap between the blocks stacked on a screen. */
val BlockSpacing: Arrangement.Vertical = Arrangement.spacedBy(PebbleDimens.Space16)
