"""Run on the VPS: does the price on Polymarket's page move in this server's browser?"""
import re
import time

from playwright.sync_api import sync_playwright

start = int(time.time()) // 300 * 300
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chromium")
    major = browser.version.split(".")[0]
    page = browser.new_page(viewport={"width": 412, "height": 900}, color_scheme="dark",
                            user_agent=f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36")
    page.goto(f"https://polymarket.com/event/btc-updown-5m-{start}", wait_until="domcontentloaded", timeout=60000)
    label = page.get_by_text(re.compile(r"^price to beat$", re.I)).filter(visible=True).first
    label.wait_for(timeout=30000)
    page.wait_for_timeout(5000)
    top = max(label.bounding_box()["y"] - 12, 0)
    shots = []
    for _ in range(20):  # only the two prices, not the chart under them
        shots.append(page.screenshot(clip={"x": 0, "y": top, "width": 412, "height": 76}))
        page.wait_for_timeout(1000)
    print("CHANGES:", sum(a != b for a, b in zip(shots, shots[1:])), "of 19")
    page.screenshot(path="price.png")
    browser.close()
