package com.mainnetwallet.polybot.ui.overview

import android.annotation.SuppressLint
import android.graphics.Color
import android.view.MotionEvent
import android.view.ViewGroup
import android.view.ViewOutlineProvider
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import kotlinx.coroutines.delay

private const val WINDOW_SECONDS = 300L

private fun windowStart(): Long = System.currentTimeMillis() / 1000 / WINDOW_SECONDS * WINDOW_SECONDS

// The WebView keeps a full page height; a native frame shows only a strip of it (or a taller one when opened).
private const val PAGE_HEIGHT_DP = 900
private const val STRIP_DP = 60
// Height of the row itself (label and price): the strip leaves the same space above and below it.
private const val ROW_DP = 42
private const val FULL_DP = 480

/**
 * [top, left, right, red, green, blue] of the visible price row: its place in the view (CSS px, which equal dp)
 * and the page colour behind it. null while the "Price To Beat" label is not there.
 */
private const val FIND_JS = """
(function () {
  if (!document.body) return null;
  // The price's digits roll on every change, and the price never stops changing: show them still.
  document.querySelectorAll('number-flow-react, number-flow').forEach(function (f) {
    if (f.__still) return;
    f.__still = true;
    Object.defineProperty(f, '_animated', { configurable: true, get: function () { return false; }, set: function () {} });
    f.computedAnimated = false;
    if (f.shadowRoot) f.shadowRoot.getAnimations().forEach(function (a) { try { a.finish(); } catch (e) {} });
  });
  var walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    if (walk.currentNode.nodeValue.trim().toLowerCase() !== 'price to beat') continue;
    var label = walk.currentNode.parentElement;
    var r = label.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    // The row ends with the current price: measure what stands level with the label and the price under it.
    var row = label;
    while (row.parentElement && row.textContent.toLowerCase().indexOf('current price') < 0) row = row.parentElement;
    var left = r.left, right = r.right;
    var take = function (b) {
      if (b.width > 0 && b.top >= r.top - 8 && b.top < r.top + 40) {
        left = Math.min(left, b.left);
        right = Math.max(right, b.right);
      }
    };
    var texts = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    var range = document.createRange();
    while (texts.nextNode()) {
      if (!texts.currentNode.nodeValue.trim()) continue;
      range.selectNodeContents(texts.currentNode);
      take(range.getBoundingClientRect());
    }
    row.querySelectorAll('number-flow-react, number-flow').forEach(function (f) { take(f.getBoundingClientRect()); });
    var color = [0, 0, 0];
    for (var e = label; e; e = e.parentElement) {
      var c = getComputedStyle(e).backgroundColor.match(/[\d.]+/g);
      if (c && (c.length < 4 || Number(c[3]) > 0.5)) { color = c.slice(0, 3).map(Number); break; }
    }
    return [r.top, left, right].concat(color);
  }
  return null;
})()
"""

/**
 * polymarket.com's price row for the live 5-minute market, loaded by this phone itself, so it moves as the
 * website does. Display only. The bigger view takes touches, to close a popup that covers the page.
 */
@SuppressLint("SetJavaScriptEnabled", "ClickableViewAccessibility")
@Composable
fun PolymarketPriceCard(modifier: Modifier = Modifier) {
    var start by remember { mutableLongStateOf(windowStart()) }
    var full by remember { mutableStateOf(false) }
    var web by remember { mutableStateOf<WebView?>(null) }
    var found by remember { mutableStateOf(false) }
    var row by remember { mutableStateOf<List<Float>?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var reload by remember { mutableLongStateOf(0L) }

    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            start = windowStart()
        }
    }
    // A new window, or "Reload", gives the website another try.
    LaunchedEffect(start, reload) { error = null }
    LaunchedEffect(web, start, reload) {
        val view = web ?: return@LaunchedEffect
        found = false
        view.loadUrl("https://polymarket.com/event/btc-updown-5m-$start")
        var ticks = 0
        while (true) {
            delay(500)
            view.evaluateJavascript(FIND_JS) { result ->
                val values = result?.removeSurrounding("[", "]")?.split(",")?.mapNotNull { it.toFloatOrNull() }
                found = values?.size == 6
                if (found) row = values
            }
            if (++ticks == 40 && !found) error = "price not found after 20 seconds"
        }
    }
    // The page costs data and battery: stop it while the app is not on screen.
    LifecycleEventEffect(Lifecycle.Event.ON_PAUSE) { web?.onPause() }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { web?.onResume() }

    Column(modifier.fillMaxWidth()) {
        val problem = error
        if (problem != null) {
            Text(
                "Phone view: $problem. Tap to retry, or choose Server in Settings.",
                modifier = Modifier.fillMaxWidth().clickable { reload++ }.padding(8.dp),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
            )
            return@Column
        }
        val shownDp = if (full) FULL_DP else STRIP_DP
        val top = row?.get(0) ?: 200f
        val margin = if (full) 150f else (STRIP_DP - ROW_DP) / 2f
        val shift = (top - margin).coerceIn(0f, (PAGE_HEIGHT_DP - shownDp).toFloat())
        AndroidView(
            // The page is taller than the card: without both clips it draws over the cards around it.
            modifier = Modifier.fillMaxWidth().height(shownDp.dp).clipToBounds(),
            factory = { context ->
                val page = WebView(context).apply {
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.useWideViewPort = true
                    settings.textZoom = 100 // the phone's font size setting would break the page's layout
                    // Present as the phone's browser rather than an embedded view.
                    settings.userAgentString = settings.userAgentString.replace("; wv", "")
                    webViewClient = object : WebViewClient() {
                        // The card stays on Polymarket: other links do nothing.
                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                            val host = request.url.host.orEmpty()
                            val ours = host == "polymarket.com" || host.endsWith(".polymarket.com")
                            return request.isForMainFrame && !(request.url.scheme == "https" && ours)
                        }

                        override fun onReceivedError(view: WebView, request: WebResourceRequest, e: WebResourceError) {
                            if (request.isForMainFrame) error = "did not load (${e.description})"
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
            update = { frame ->
                val view = frame.getChildAt(0) as WebView
                val density = frame.resources.displayMetrics.density
                view.translationY = -shift * density
                // Cropped: move the row to the middle, and paint the gap it leaves in the page's own colour.
                val place = row
                view.translationX = if (full || place == null || view.width == 0) {
                    0f
                } else {
                    ((view.width / density - (place[2] - place[1])) / 2f - place[1]) * density
                }
                if (place != null) frame.setBackgroundColor(Color.rgb(place[3].toInt(), place[4].toInt(), place[5].toInt()))
                val touchable = full
                view.setOnTouchListener { v, event ->
                    // Open: the page gets the finger, not the screen's scrolling. Cropped: touches are ignored.
                    if (touchable && event.actionMasked == MotionEvent.ACTION_DOWN) {
                        v.parent.requestDisallowInterceptTouchEvent(true)
                    }
                    !touchable
                }
            },
            onRelease = {
                web = null
                (it.getChildAt(0) as WebView).destroy()
            },
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(
                (if (found) "phone · polymarket.com" else "phone · loading…") +
                    if (full) " · tap to crop" else " · tap for a bigger view",
                modifier = Modifier.clickable {
                    if (full) web?.evaluateJavascript("window.scrollTo(0, 0)", null)
                    full = !full
                }.padding(horizontal = 8.dp, vertical = 2.dp),
                style = MaterialTheme.typography.bodySmall,
            )
            Text(
                "Reload",
                modifier = Modifier.clickable { reload++ }.padding(horizontal = 8.dp, vertical = 2.dp),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.primary,
            )
        }
    }
}
