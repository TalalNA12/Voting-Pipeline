"""
Pytest + Selenium WebDriver configuration (Stage 5).
Automatically captures browser screenshots on test failures for debugging/troubleshooting.
"""

import os
import time
from datetime import datetime

import pytest
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

SCREENSHOT_DIR = os.getenv("SCREENSHOT_DIR", "functional-reports/screenshots")
APP_URL = os.getenv("APP_URL", "http://frontend-service:5000").rstrip("/")
SELENIUM_REMOTE_URL = os.getenv("SELENIUM_REMOTE_URL", "http://selenium-chrome:4444/wd/hub")


def wait_for_service(url: str, timeout: int = 60):
    """Poll the application's aggregated /api/status endpoint until all 3 services are healthy."""
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            resp = requests.get(f"{url}/api/status", timeout=3)
            if resp.status_code == 200 and resp.json().get("healthy"):
                return
            last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
        except Exception as exc:
            last_err = str(exc)
        time.sleep(2)
    raise RuntimeError(f"Application at {url} did not become healthy in {timeout}s: {last_err}")


@pytest.fixture(scope="session")
def app_url():
    wait_for_service(APP_URL, timeout=60)
    return APP_URL


@pytest.fixture(scope="function")
def driver(request):
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    chrome_options = Options()
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--window-size=1366,900")

    if SELENIUM_REMOTE_URL:
        # Wait for Selenium Grid readiness
        grid_deadline = time.time() + 45
        while time.time() < grid_deadline:
            try:
                r = requests.get(f"{SELENIUM_REMOTE_URL.replace('/wd/hub', '')}/status", timeout=3)
                if r.status_code == 200 and r.json().get("value", {}).get("ready"):
                    break
            except Exception:
                pass
            time.sleep(2)
        drv = webdriver.Remote(command_executor=SELENIUM_REMOTE_URL, options=chrome_options)
    else:
        drv = webdriver.Chrome(options=chrome_options)

    drv.implicitly_wait(10)
    request.node._selenium_driver = drv
    yield drv
    drv.quit()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """Capture a PNG screenshot automatically whenever a functional test fails."""
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        drv = getattr(item, "_selenium_driver", None)
        if drv is not None:
            os.makedirs(SCREENSHOT_DIR, exist_ok=True)
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            safe_name = item.name.replace("/", "_").replace("::", "_")
            filepath = os.path.join(SCREENSHOT_DIR, f"{safe_name}_FAILED_{timestamp}.png")
            try:
                drv.save_screenshot(filepath)
                print(f"\n[Selenium] Failure screenshot saved to: {filepath}")
            except Exception as exc:
                print(f"\n[Selenium] Failed to save failure screenshot: {exc}")
