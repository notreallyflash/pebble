package com.notreallyflash.pebble

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import com.notreallyflash.pebble.ui.PebbleApp
import com.notreallyflash.pebble.ui.theme.PebbleTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as PebbleApplication).container
        setContent {
            PebbleTheme {
                PebbleApp(container)
            }
        }
    }
}
