package com.mainnetwallet.polybot.ui.overview

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.mainnetwallet.polybot.data.net.PriceStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

/** Polymarket's price row, photographed by the server (the phone itself need not reach Polymarket). */
@Composable
fun PriceViewCard(stream: PriceStream, modifier: Modifier = Modifier) {
    var picture by remember { mutableStateOf<ImageBitmap?>(null) }
    var message by remember { mutableStateOf("Polymarket price: starting on the server…") }
    var info by remember { mutableStateOf("") }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(stream, owner) {
        // Connected only while the app is on screen, so the server's browser can close otherwise.
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                try {
                    stream.watch { event ->
                        when (event) {
                            is PriceStream.Event.Picture -> {
                                val bitmap = withContext(Dispatchers.Default) {
                                    BitmapFactory.decodeByteArray(event.jpeg, 0, event.jpeg.size)
                                }
                                picture = bitmap?.asImageBitmap()
                            }
                            is PriceStream.Event.Status -> {
                                info = event.info
                                if (!event.live) picture = null
                                message = event.error.ifEmpty { "Polymarket price: loading on the server…" }
                            }
                        }
                    }
                    message = "Polymarket price: reconnecting…"
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    message = "Polymarket price: ${e.message}"
                }
                picture = null  // never leave an old price on screen
                delay(1000)
            }
        }
    }
    val shown = picture
    if (shown != null) {
        Column(modifier.fillMaxWidth()) {
            Image(
                shown,
                contentDescription = "Polymarket price to beat and current price",
                modifier = Modifier.fillMaxWidth().aspectRatio(412f / 96f).clip(RoundedCornerShape(16.dp)),
                contentScale = ContentScale.FillWidth,
            )
            Text(
                info,
                style = MaterialTheme.typography.labelSmall,
                color = if (info.startsWith("STUCK")) MaterialTheme.colorScheme.error else Color.Unspecified,
            )
        }
    } else {
        Text(message, modifier = modifier.fillMaxWidth(), style = MaterialTheme.typography.bodySmall)
    }
}
