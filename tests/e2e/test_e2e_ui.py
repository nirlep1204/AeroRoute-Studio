import threading
import time

import pytest
import uvicorn

playwright_sync = pytest.importorskip("playwright.sync_api")


def test_playwright_ui_smoke():
    from src.api import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    time.sleep(1.0)

    try:
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto("http://127.0.0.1:8765/", wait_until="networkidle")
            assert "AeroRoute Studio" in page.title()
            assert page.locator("#compareTableBody tr").count() >= 5
            browser.close()
    finally:
        server.should_exit = True
