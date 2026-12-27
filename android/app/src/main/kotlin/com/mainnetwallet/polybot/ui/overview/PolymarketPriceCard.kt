package com.mainnetwallet.polybot.ui.overview

import android.annotation.SuppressLint
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay

private const val WINDOW_SECONDS = 300L

private fun windowStart(): Long = System.currentTimeMillis() / 1000 / WINDOW_SECONDS * WINDOW_SECONDS

// The WebView keeps a full page height; a native frame shows only a strip of it (or a taller one when tapped).
private const val PAGE_HEIGHT_DP = 900
private const val STRIP_DP = 96
private const val FULL_DP = 480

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
@SuppressLint("SetJavaScriptEnabled", "ClickableViewAccessibility")
@Composable
fun PolymarketPriceCard(modifier: Modifier = Modifier, fallback: @Composable () -> Unit) {
    var start by remember { mutableLongStateOf(windowStart()) }
    var full by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1_000)
            start = windowStart()
        }
    }
    // One WebView is kept, so connections and cache carry over; each new window only changes its address.
    run {
        var web by remember { mutableStateOf<WebView?>(null) }
        var progress by remember { mutableIntStateOf(0) }
        var found by remember { mutableStateOf(false) }
        var top by remember { mutableFloatStateOf(200f) }
        var error by remember { mutableStateOf<String?>(null) }
        // Each new window gives the website another try.
        LaunchedEffect(start) { error = null }
        LaunchedEffect(web, start) {
            val view = web ?: return@LaunchedEffect
            found = false
            error = null
            progress = 0
            view.loadUrl("https://polymarket.com/event/btc-updown-5m-$start")
            var ticks = 0
            while (true) {
                delay(500)
                if (++ticks == 40 && progress < 100 && !found) error = "Did not load in 20 seconds"
                view.evaluateJavascript(FIND_JS) { result ->
                    val y = result?.toFloatOrNull() ?: -1f
                    found = y >= 0f
                    if (found) top = y
                }
            }
        }
        val shift = (top - if (full) 150f else 12f).coerceIn(0f, (PAGE_HEIGHT_DP - FULL_DP).toFloat())
        val status = error ?: when {
            found -> "polymarket.com"
            progress < 100 -> "Loading $progress%"
            else -> "Page loaded, price not found"
        }
        Column(modifier.fillMaxWidth()) {
            // The phone cannot reach Polymarket (usually the VPN is off): show the server's picture instead.
            if (error != null) {
                fallback()
                Text("Website view unavailable ($status). Turn the VPN on for the live view.", style = MaterialTheme.typography.labelSmall)
                return@Column
            }
            AndroidView(
                // The page is taller than the card: without both clips it draws over the cards around it.
                modifier = Modifier.fillMaxWidth().height(if (full) FULL_DP.dp else STRIP_DP.dp).clipToBounds(),
                factory = { context ->
                    val page = WebView(context).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.useWideViewPort = true
                        // Present as the phone's browser rather than an embedded view.
                        settings.userAgentString = settings.userAgentString.replace("; wv", "")
                        setOnTouchListener { _, _ -> true }
                        webChromeClient = object : WebChromeClient() {
                            override fun onProgressChanged(view: WebView, newProgress: Int) {
                                progress = newProgress
                            }
                        }
                        webViewClient = object : WebViewClient() {
                            override fun onReceivedError(view: WebView, request: WebResourceRequest, e: WebResourceError) {
                                if (request.isForMainFrame) error = "Did not load: ${e.description}"
                            }

                            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                                if (request.isForMainFrame) error = "Polymarket returned HTTP ${response.statusCode}"
                            }
                        }
                        web = this
                    }
                    val height = (PAGE_HEIGHT_DP * context.resources.displayMetrics.density).toInt()
                    FrameLayout(context).apply {
                        outlineProvider = ViewOutlineProvider.BOUNDS
                        clipToOutline = true
                        addView(page, FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, height))
                    }
                },
                update = { frame -> frame.getChildAt(0).translationY = -shift * frame.resources.displayMetrics.density },
                onRelease = {
                    web = null
                    (it.getChildAt(0) as WebView).destroy()
                },
            )
            Text(
                status + if (full) " · tap here to crop" else " · tap here for a bigger view",
                modifier = Modifier.fillMaxWidth().clickable { full = !full }.padding(8.dp),
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}
