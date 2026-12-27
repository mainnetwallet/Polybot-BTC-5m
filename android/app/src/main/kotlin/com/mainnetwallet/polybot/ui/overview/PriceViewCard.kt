package com.mainnetwallet.polybot.ui.overview

import android.graphics.BitmapFactory
import android.util.Base64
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
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.mainnetwallet.polybot.data.net.BotApi
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/** Polymarket's price row, photographed by the server (the phone itself need not reach Polymarket). */
@Composable
fun PriceViewCard(api: BotApi, modifier: Modifier = Modifier) {
    var picture by remember { mutableStateOf<ImageBitmap?>(null) }
    var message by remember { mutableStateOf("Polymarket price: starting on the server…") }
    var info by remember { mutableStateOf("") }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(api, owner) {
        // Asks only while the app is on screen, so the server's browser can close otherwise.
        owner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                try {
                    val (image, error, live) = api.priceView()
                    info = live
                    picture = if (image.isEmpty()) {
                        null
                    } else {
                        val bytes = Base64.decode(image, Base64.DEFAULT)
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }
                    message = error.ifEmpty { "Polymarket price: loading on the server…" }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    picture = null
                    message = "Polymarket price: ${e.message}"
                }
                delay(500)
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
            Text(info, style = MaterialTheme.typography.labelSmall)
        }
    } else {
        Text(message, modifier = modifier.fillMaxWidth(), style = MaterialTheme.typography.bodySmall)
    }
}
