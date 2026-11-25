"""Browser diagnostics for the local Grafana/Jaeger pages."""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page(viewport={"width": 1600, "height": 1100})
    page.on("pageerror", lambda error: print("ERROR", error, flush=True))
    page.on("response", lambda response: print("HTTP", response.status, response.url, flush=True)
            if response.status >= 400 else None)
    page.goto("http://localhost:3000/d/day14-agent-overview/agent?from=now-5m&to=now", wait_until="networkidle")
    page.wait_for_timeout(20000)
    print("BODY", page.inner_text("body")[:8000], flush=True)
    print("CANVAS", page.locator("canvas").count(), flush=True)
    browser.close()
