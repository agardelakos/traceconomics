"""Shared fixtures for the Selenium browser tests.

Run them with `pytest tests/selenium --selenium` (add `-n auto` for one Chrome per CPU) after
building the site (`npm run build` in site/). They serve `site/dist` from this process, unless
`--base-url` points them at another server (the `host` tests need one that applies the site's
headers, such as `npx wrangler dev`).

Chrome is Chrome for Testing at one pinned version (chrome.py), fetched by Selenium Manager into
~/.cache/selenium on first use, so every machine and CI run uses the same browser.

One Chrome per worker is kept for the whole run and reset between tests (storage, cookies,
emulation, logs), because starting Chrome for every test would cost about a second each. The
phone and no-script browsers are separate Chromes, started the first time a test asks for one.

After every test the browser's console must hold no error; a test that expects one says so with
`@pytest.mark.console_errors`. A failing test leaves a screenshot, the page's HTML and the console
in site/selenium-report/failures/.

With TRACECONOMICS_COVERAGE=on and TRACECONOMICS_CODE_MAP=on (and a coverage build), each test's
coverage of the site's scripts is recorded for the wiki's code map (page_coverage.py).
"""

import json
import os
import re
import shutil

import chrome
import page_coverage
import pytest
from helpers import BLOCKED, DIST, REPORT, Site
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from server import BLANK, StaticServer

DESKTOP = (1280, 900)
# Pixel 7, as Chrome's device list has it.
PHONE = {
    "deviceMetrics": {"width": 412, "height": 915, "pixelRatio": 2.625, "touch": True, "mobile": True},
    "userAgent": "Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/156.0.0.0 Mobile Safari/537.36",
}


def pytest_configure(config):
    if page_coverage.ON:
        page_coverage.install()
    config.addinivalue_line("markers", "console_errors: the test expects errors in the browser's console")
    config.addinivalue_line("markers", "phone: the test uses the phone browser")


def pytest_sessionstart(session):
    # Failure reports are for this run only. Under xdist only the controller clears them, before
    # any worker starts.
    if not hasattr(session.config, "workerinput"):
        shutil.rmtree(REPORT / "failures", ignore_errors=True)
        page_coverage.clear()


def _options(*, phone=False, scripts=True) -> webdriver.ChromeOptions:
    o = webdriver.ChromeOptions()
    o.binary_location = chrome.paths()["browser_path"]
    o.add_argument("--headless=new")
    o.add_argument("--no-first-run")
    o.add_argument("--disable-search-engine-choice-screen")
    o.add_argument("--lang=en-GB")
    o.add_experimental_option(
        "prefs",
        {
            "intl.accept_languages": "en-GB,en",
            **({} if scripts else {"profile.managed_default_content_settings.javascript": 2}),
        },
    )
    o.set_capability("goog:loggingPrefs", {"browser": "ALL", "performance": "ALL"})
    if phone:
        o.add_experimental_option("mobileEmulation", PHONE)
    else:
        o.add_argument(f"--window-size={DESKTOP[0]},{DESKTOP[1]}")
        # Headless Chrome reports no pointer at all ("hover: none"), unlike a desktop with a mouse,
        # and the site's mouse-only behaviour (terms open on hover) would never run.
        o.add_argument(
            "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"
        )
    return o


class _Pool:
    """The worker's Chromes, started when first asked for, closed at the end of the run."""

    def __init__(self):
        self._drivers: dict[str, webdriver.Chrome] = {}
        self.recorders: dict[str, page_coverage.Recorder] = {}

    def get(self, kind: str) -> webdriver.Chrome:
        if kind not in self._drivers:
            # With both paths given, Selenium doesn't call Selenium Manager again.
            d = webdriver.Chrome(
                service=Service(chrome.paths()["driver_path"]),
                options=_options(phone=kind == "phone", scripts=kind != "noscript"),
            )
            d.set_page_load_timeout(30)
            d.execute_cdp_cmd("Network.enable", {})
            self._drivers[kind] = d
            # With scripts off there is nothing to record.
            if page_coverage.ON and kind != "noscript":
                worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
                self.recorders[kind] = page_coverage.Recorder(d, f"{worker}-{kind}")
        return self._drivers[kind]

    def close(self):
        for d in self._drivers.values():
            d.quit()


@pytest.fixture(scope="session")
def base_url(request):
    given = request.config.getoption("--base-url")
    if given:
        yield given.rstrip("/")
        return
    try:
        server = StaticServer(DIST)
    except FileNotFoundError as e:
        pytest.exit(str(e), returncode=4)
    with server:
        yield server.url


@pytest.fixture(scope="session")
def _pool():
    pool = _Pool()
    yield pool
    pool.close()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    setattr(item, f"_report_{report.when}", report)
    return report


def _reset(driver, base_url, *, recording=False):
    """Back to a blank page with nothing stored, as a new visitor.

    When the test's coverage is recorded, the blank page is on the site's origin (the test server's
    own, server.BLANK): the profiler starts there and survives the test's first page.
    """
    origin = re.match(r"https?://[^/]+", base_url)[0]
    driver.get(origin + BLANK if recording else "about:blank")
    driver.execute_cdp_cmd("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"})
    driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
    # The analytics beacon is only in release builds; if one ever sneaks into a test build it must
    # not reach Cloudflare. (Set on every reset: a test may block more, to see a page fail.)
    driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": BLOCKED})
    # A test may slow some requests down (the font files, to see the page laid out before they
    # arrive) or turn the cache off; the next test on this Chrome must get the plain network back.
    driver.execute_cdp_cmd("Network.emulateNetworkConditionsByRule", {"offline": False, "matchedNetworkConditions": []})
    driver.execute_cdp_cmd("Network.setCacheDisabled", {"cacheDisabled": False})
    driver.execute_cdp_cmd("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": ""}]})
    for kind in ("browser", "performance"):
        driver.get_log(kind)


def _save_failure(item, site: Site, console: list[dict]):
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", item.nodeid.split("tests/selenium/")[-1])[:150]
    out = REPORT / "failures" / name
    out.mkdir(parents=True, exist_ok=True)
    d = site.driver
    try:
        d.save_screenshot(str(out / "screenshot.png"))
        (out / "page.html").write_text(d.page_source, encoding="utf-8", newline="\n")
        (out / "url.txt").write_text(d.current_url + "\n", encoding="utf-8", newline="\n")
    except Exception as e:  # noqa: BLE001  a broken page must not hide the test's own failure
        (out / "capture-error.txt").write_text(repr(e) + "\n", encoding="utf-8", newline="\n")
    (out / "console.json").write_text(
        json.dumps(console, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def _site_fixture(kind):
    @pytest.fixture
    def fixture(request, _pool, base_url):
        driver = _pool.get(kind)
        # Recorded only against the suite's own server, which has the blank page to start from.
        recorder = None if request.config.getoption("--base-url") else _pool.recorders.get(kind)
        _reset(driver, base_url, recording=recorder is not None)
        if recorder is not None:
            recorder.start()
        site = Site(driver, base_url, phone=kind == "phone")
        try:
            yield site
        finally:
            if recorder is not None:
                recorder.stop(request.node.nodeid)
        console = site.console()
        call = getattr(request.node, "_report_call", None)
        if call is not None and call.failed:
            _save_failure(request.node, site, console)
        errors = [e for e in console if e["level"] == "SEVERE"]
        if errors and not request.node.get_closest_marker("console_errors") and (call is None or call.passed):
            pytest.fail("errors in the browser's console:\n" + "\n".join(e["message"] for e in errors), pytrace=False)

    return fixture


site = _site_fixture("desktop")
phone = _site_fixture("phone")
noscript = _site_fixture("noscript")


@pytest.fixture
def host_url(request):
    """The tests of the host's own headers need a real host, not the test process's server."""
    given = request.config.getoption("--base-url")
    if not given:
        pytest.skip("needs --base-url: a server that applies the site's headers (npx wrangler dev)")
    return given.rstrip("/")
