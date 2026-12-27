"""Run on the VPS: what does Polymarket's page send to its realtime stream, and what comes back?"""
import base64
import time

from playwright.sync_api import sync_playwright

start = int(time.time()) // 300 * 300
streams: dict = {}  # CDP request id -> what was seen


def sending(event):
    request = event["request"]
    if "RealtimeUnifiedService" not in request["url"] or request["method"] == "OPTIONS":
        return
    body = b"".join(base64.b64decode(e.get("bytes", "")) for e in request.get("postDataEntries", []))
    headers = {k: (v if k.lower() not in ("authorization", "cookie") else f"<{len(v)} chars>") for k, v in request["headers"].items()}
    streams[event["requestId"]] = {"url": request["url"], "headers": headers, "body": body or request.get("postData", ""),
                                   "chunks": [], "count": 0, "type": ""}


def keep(stream, data):
    if not data:
        return
    chunk = base64.b64decode(data)
    stream["count"] += 1
    wanted = b"btc" in chunk.lower() and sum(b"btc" in c.lower() for c in stream["chunks"]) < 4
    if len(stream["chunks"]) < 2 or wanted:
        stream["chunks"].append(chunk[:600])


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium")
    major = browser.version.split(".")[0]
    context = browser.new_context(service_workers="block", user_agent=f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36")
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")
    waiting: list = []
    cdp.on("Network.requestWillBeSent", sending)
    cdp.on("Network.responseReceived", lambda e: waiting.append(e) if e["requestId"] in streams else None)
    cdp.on("Network.dataReceived", lambda e: keep(streams[e["requestId"]], e.get("data")) if e["requestId"] in streams else None)
    page.goto(f"https://polymarket.com/event/btc-updown-5m-{start}", wait_until="commit", timeout=60000)
    end = time.time() + 20
    while time.time() < end:
        page.wait_for_timeout(100)
        while waiting:
            event = waiting.pop(0)
            stream = streams[event["requestId"]]
            stream["type"] = f'{event["response"]["status"]} {event["response"]["mimeType"]}'
            try:
                keep(stream, cdp.send("Network.streamResourceContent", {"requestId": event["requestId"]}).get("bufferedData"))
            except Exception as error:
                print("stream read failed:", str(error).splitlines()[0])
    browser.close()

print("streams:", len(streams))
for stream in list(streams.values())[:3]:
    print("\nURL", stream["url"], "|", stream["type"], "| chunks:", stream["count"])
    print("HEADERS", stream["headers"])
    print("BODY", stream["body"][:700])
    for chunk in stream["chunks"]:
        print("GOT", chunk)
