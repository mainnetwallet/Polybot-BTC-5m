"""Run on the VPS: can a headless browser there open Polymarket and read the price row?"""
import re
import time

from playwright.sync_api import sync_playwright

start = int(time.time()) // 300 * 300
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 412, "height": 900}, device_scale_factor=2, color_scheme="dark")
    response = page.goto(f"https://polymarket.com/event/btc-updown-5m-{start}", wait_until="domcontentloaded", timeout=60000)
    print("HTTP", response.status)
    try:
        label = page.get_by_text(re.compile(r"^price to beat$", re.I)).filter(visible=True).first
        label.wait_for(timeout=30000)
        page.wait_for_timeout(3000)
        y = label.bounding_box()["y"]
        page.screenshot(path="price.png", full_page=True, clip={"x": 0, "y": max(y - 12, 0), "width": 412, "height": 110})
        print("FOUND:", label.locator("xpath=../..").inner_text().replace("\n", " | "))
    except Exception as error:
        page.screenshot(path="price.png")
        print("NOT FOUND:", str(error).splitlines()[0])
        print(page.inner_text("body")[:300])
    browser.close()
