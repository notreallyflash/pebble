package com.notreallyflash.pebble.ui.components

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import com.notreallyflash.pebble.R
import com.notreallyflash.pebble.ui.theme.PebbleColors
import com.notreallyflash.pebble.ui.theme.PebbleDimens
import com.notreallyflash.pebble.ui.theme.PebbleType

/**
 * A full-screen form: a close action and title, the space it records into, the fields, and
 * the primary action pinned below them so it stays above the keyboard.
 */
@Composable
fun FormScreen(
    title: String,
    spaceLabel: String,
    onClose: () -> Unit,
    action: @Composable () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = PebbleDimens.Space8, end = PebbleDimens.Space20, top = PebbleDimens.Space8),
            horizontalArrangement = Arrangement.spacedBy(PebbleDimens.Space4),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(PebbleDimens.TouchMin)
                    .clip(CircleShape)
                    .clickable(role = Role.Button, onClick = onClose),
                contentAlignment = Alignment.Center,
            ) {
                Icon(painterResource(R.drawable.ic_close), contentDescription = "Close", tint = PebbleColors.IconDefault)
            }
            Text(
                title,
                style = PebbleType.HeadingSm,
                color = PebbleColors.TextPrimary,
                modifier = Modifier.weight(1f).semantics { heading() },
                maxLines = 1,
            )
            SpaceChip(spaceLabel)
        }
        Column(
            modifier = Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = PebbleDimens.Space20, vertical = PebbleDimens.Space16),
            verticalArrangement = Arrangement.spacedBy(PebbleDimens.Space20),
            content = content,
        )
        Box(modifier = Modifier.fillMaxWidth().padding(horizontal = PebbleDimens.Space20, vertical = PebbleDimens.Space12)) {
            action()
        }
    }
}
