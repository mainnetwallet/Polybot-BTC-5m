package com.mainnetwallet.polybot.ui.overview

import android.annotation.SuppressLint
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay

private const val WINDOW_SECONDS = 300L

private fun windowStart(): Long = System.currentTimeMillis() / 1000 / WINDOW_SECONDS * WINDOW_SECONDS

/** Hides everything on the page except the block holding "Price To Beat" and "Current Price". True once found. */
private const val CROP_JS = """
(function () {
  var label = Array.prototype.find.call(document.querySelectorAll('body *'), function (e) {
    return e.textContent.trim().toLowerCase() === 'price to beat';
  });
  if (!label) return false;
  var box = label;
  while (box && box.textContent.toLowerCase().indexOf('current price') < 0) box = box.parentElement;
  if (!box || box === document.body) return false;
  for (var n = box; n && n !== document.body; n = n.parentElement) {
    Array.prototype.forEach.call(n.parentElement.children, function (s) {
      if (s !== n) s.style.setProperty('display', 'none', 'important');
    });
    n.style.setProperty('margin', '0', 'important');
    n.style.setProperty('padding', '0', 'important');
    n.style.setProperty('min-height', '0', 'important');
  }
  document.body.style.setProperty('padding', '12px', 'important');
  document.body.style.setProperty('margin', '0', 'important');
  window.scrollTo(0, 0);
  return true;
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
        var ready by remember { mutableStateOf(false) }
        LaunchedEffect(web) {
            val view = web ?: return@LaunchedEffect
            while (true) {
                delay(500)
                view.evaluateJavascript(CROP_JS) { ready = it == "true" }
            }
        }
        Box(
            modifier.fillMaxWidth().height(96.dp).clip(RoundedCornerShape(16.dp)),
            contentAlignment = Alignment.Center,
        ) {
            AndroidView(
                modifier = Modifier.matchParentSize().alpha(if (ready) 1f else 0f),
                factory = { context ->
                    WebView(context).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        webViewClient = WebViewClient()
                        loadUrl("https://polymarket.com/event/btc-updown-5m-$start")
                        web = this
                    }
                },
                onRelease = { it.destroy() },
            )
            // Takes the touches so the page cannot be tapped or scrolled.
            Box(Modifier.matchParentSize().pointerInput(Unit) {})
            if (!ready) Text("Loading Polymarket price…", style = MaterialTheme.typography.bodySmall)
        }
    }
}
