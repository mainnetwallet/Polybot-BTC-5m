"""Run on the VPS: which live feed does Polymarket's page read the BTC price from?"""
import re
import time

from playwright.sync_api import sync_playwright

start = int(time.time()) // 300 * 300
feeds: dict = {}
requests: set = set()


def watch(socket):
    feed = feeds.setdefault(socket.url.split("?")[0], {"count": 0, "sent": [], "got": []})

    def sent(payload):
        if len(feed["sent"]) < 4:
            feed["sent"].append(str(payload)[:250])

    def got(payload):
        feed["count"] += 1
        if len(feed["got"]) < 3 and re.search(r"btc|bitcoin|chainlink", str(payload), re.I):
            feed["got"].append(str(payload)[:400])

    socket.on("framesent", sent)
    socket.on("framereceived", got)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium")
    major = browser.version.split(".")[0]
    page = browser.new_page(user_agent=f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36")
    page.on("websocket", watch)
    page.on("request", lambda r: requests.add(r.url.split("?")[0]) if re.search(r"price|chainlink|stream", r.url, re.I) else None)
    page.goto(f"https://polymarket.com/event/btc-updown-5m-{start}", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(15000)
    browser.close()

for url, feed in feeds.items():
    print("\nSOCKET", url, "| messages in 15s:", feed["count"])
    for text in feed["sent"]:
        print("  sent:", text)
    for text in feed["got"]:
        print("  got: ", text)
print("\nREQUESTS:", *sorted(requests)[:15], sep="\n  ")
