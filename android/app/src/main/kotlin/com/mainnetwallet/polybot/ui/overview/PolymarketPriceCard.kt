package com.mainnetwallet.polybot.ui.overview

import android.annotation.SuppressLint
import android.view.ViewGroup
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay

private const val WINDOW_SECONDS = 300L

private fun windowStart(): Long = System.currentTimeMillis() / 1000 / WINDOW_SECONDS * WINDOW_SECONDS

// The page is laid out at this height and only a 96dp strip of it is shown. The page itself is not modified.
private const val PAGE_HEIGHT_DP = 900
private const val DEFAULT_TOP_DP = 200f

/** Page position (CSS px, which equal dp) of the visible "Price To Beat" label, or -1 while it is not there. */
private const val FIND_JS = """
(function () {
  var all = document.querySelectorAll('body *');
  for (var i = 0; i < all.length; i++) {
    if (all[i].textContent.trim().toLowerCase() !== 'price to beat') continue;
    var r = all[i].getBoundingClientRect();
    if (r.width > 0 && r.height > 0) return r.top + window.scrollY;
  }
  return -1;
})()
"""

/** The official polymarket.com price row for the live 5-minute market. Display only. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun PolymarketPriceCard(modifier: Modifier = Modifier) {
    var start by remember { mutableLongStateOf(windowStart()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1_000)
            start = windowStart()
        }
    }
    // A new window gets a fresh WebView, so the previous round's price is never left on screen.
    key(start) {
        var web by remember { mutableStateOf<WebView?>(null) }
        var top by remember { mutableFloatStateOf(DEFAULT_TOP_DP) }
        var error by remember { mutableStateOf<String?>(null) }
        LaunchedEffect(web) {
            val view = web ?: return@LaunchedEffect
            while (true) {
                delay(500)
                view.evaluateJavascript(FIND_JS) { result ->
                    val y = result?.toFloatOrNull() ?: -1f
                    if (y >= 0f) top = (y - 12f).coerceIn(0f, PAGE_HEIGHT_DP - 96f)
                }
            }
        }
        Box(
            modifier.fillMaxWidth().height(96.dp).clip(RoundedCornerShape(16.dp)),
            contentAlignment = Alignment.Center,
        ) {
            AndroidView(
                modifier = Modifier
                    .fillMaxWidth()
                    .wrapContentHeight(Alignment.Top, unbounded = true)
                    .height(PAGE_HEIGHT_DP.dp)
                    .offset(y = -top.dp),
                factory = { context ->
                    WebView(context).apply {
                        layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        webViewClient = object : WebViewClient() {
                            override fun onReceivedError(view: WebView, request: WebResourceRequest, e: WebResourceError) {
                                if (request.isForMainFrame) error = e.description.toString()
                            }
                        }
                        loadUrl("https://polymarket.com/event/btc-updown-5m-$start")
                        web = this
                    }
                },
                onRelease = { it.destroy() },
            )
            // Takes the touches so the page cannot be tapped or scrolled.
            Box(Modifier.matchParentSize().pointerInput(Unit) {})
            error?.let { Text("Polymarket did not load: $it", style = MaterialTheme.typography.bodySmall) }
        }
    }
}
