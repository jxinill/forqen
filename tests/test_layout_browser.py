"""Phase 8.2: the app drawn in a real browser. Fails if a button label wraps onto a second line ("Ope / n") or sticks
out of its column, or if a form field has more than one border, at desktop (1440px) and phone (390px) width.

The app runs on a throwaway database in a temporary folder (one Owner with the traders sample turned into an ordinary
business, so every form shows), never the real one, and with AI off. A headless Microsoft Edge or Google Chrome drives
it over the DevTools protocol; the checks themselves are tests/browser/layout_checks.js. Skipped when no such browser is
installed."""

from __future__ import annotations

import asyncio
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

httpx = pytest.importorskip("httpx")
websockets = pytest.importorskip("websockets")

ROOT = Path(__file__).resolve().parent.parent
CHECKS = (Path(__file__).parent / "browser" / "layout_checks.js").read_text(encoding="utf-8")
EMAIL = "layout.owner@example.test"
PAGES = ["home", "payments-pay", "team-payroll", "sales-orders", "money-bank", "stock-counts", "assistant",
         "settings", "settings-security", "settings-preferences", "settings-business", "settings-alerts"]  # Settings last: its own sidebar (8.3)
PUBLIC = ("/", "/signup", "/about", "/contact", "/legal", "/help", "/forgot-password")  # open without signing in
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/microsoft-edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
BROWSER = next((b for b in BROWSERS if Path(b).exists()), None)

pytestmark = [pytest.mark.slow, pytest.mark.skipif(BROWSER is None, reason="no Edge or Chrome on this computer")]

SEED = """
import os, sys
sys.path.insert(0, os.environ["FQ_ROOT"])
from forqen.app_factory import build_services
from forqen.models.business import BusinessProfileInput, BusinessType
from forqen.samples import create_sample
services = build_services()
profile = BusinessProfileInput("Temporary", "IN", "INR", BusinessType.WHOLESALE_TRADING, "Maharashtra", "Pune")
signed = services.accounts.sign_up(os.environ["FQ_EMAIL"], "Layout Owner", os.environ["FQ_PASSWORD"], business=profile)
first = services.access.accessible_businesses(signed.principal)[0][0]
sample = create_sample(services, signed.principal, "traders")
with services.db.transaction() as conn:
    conn.execute("DELETE FROM businesses WHERE id = ?", (first.id,))
    conn.execute("UPDATE businesses SET is_sample = 0, name = 'Layout Traders', setup_done = 1 WHERE id = ?", (sample,))
"""

OPEN = """(async (url) => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const last = (a) => a.getAttribute('href').split('?')[0].split('/').pop();
  const find = (u) => [...document.querySelectorAll('a[href]')].find(a => last(a) === u || (u === 'home' && last(a) === '' && a.closest('[data-testid="stSidebar"]')));
  let a = find(url);
  if (!a) {
    const s = [...document.querySelectorAll('[data-testid="stSidebar"] a[href]')].find(x => last(x).startsWith(url.split('-')[0]));
    if (s) { s.click(); for (let i = 0; i < 40 && !find(url); i++) await sleep(300); }
    a = find(url);
  }
  if (a) a.click();
  return !!a;
})"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    folder = tmp_path_factory.mktemp("layout")
    password = "Fq-" + secrets.token_urlsafe(14)
    env = {**os.environ, "FORQEN_ENV_FILE": "", "FORQEN_ENV": "test", "FORQEN_AI_PROVIDER": "none", "FORQEN_DEMO_MODE": "false",
           "FORQEN_DATABASE_PATH": str(folder / "forqen.db"), "FQ_ROOT": str(ROOT), "FQ_EMAIL": EMAIL, "FQ_PASSWORD": password}
    subprocess.run([sys.executable, "-c", SEED], env=env, check=True, capture_output=True, timeout=300)
    port = _free_port()
    server = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"), "--server.port", str(port),
                               "--server.headless", "true", "--browser.gatherUsageStats", "false"],
                              cwd=ROOT, env={k: v for k, v in env.items() if k != "FQ_PASSWORD"},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                if httpx.get(f"http://127.0.0.1:{port}/_stcore/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        yield f"http://localhost:{port}", password
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()


class _Page:
    def __init__(self, ws):
        self.ws, self.n = ws, 0

    async def send(self, method, params=None):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(await asyncio.wait_for(self.ws.recv(), 60))
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    async def js(self, expr):
        r = await self.send("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        return r.get("result", {}).get("value")

    async def until(self, expr, seconds=30):
        for _ in range(int(seconds * 2)):
            if await self.js(expr):
                return True
            await asyncio.sleep(0.5)
        return False

    async def settle(self):
        await self.until("!document.querySelector('[data-testid=stStatusWidget]')", 40)
        await asyncio.sleep(1.5)


async def _check(url: str, password: str, width: int, height: int, mobile: bool, profile: Path) -> dict[str, dict]:
    port = random.randint(20000, 40000)
    browser = subprocess.Popen([BROWSER, "--headless=new", f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "--no-first-run",
                                "--disable-extensions", "--hide-scrollbars", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    found: dict[str, dict] = {}
    try:
        target = None
        for _ in range(80):
            try:
                target = next(t for t in httpx.get(f"http://127.0.0.1:{port}/json", timeout=2).json() if t["type"] == "page")
                break
            except Exception:  # noqa: BLE001 - the browser is still starting
                time.sleep(0.25)
        assert target, "the browser did not start"
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=50_000_000, ping_interval=None) as ws:
            page = _Page(ws)
            await page.send("Page.enable")
            await page.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile})
            for path in PUBLIC:  # signed out: welcome, sign up and the public pages
                await page.send("Page.navigate", {"url": url + path})
                await asyncio.sleep(1.5)
                await page.settle()
                found[f"signed-out{path}"] = await page.js(CHECKS)
            await page.send("Page.navigate", {"url": url + "/login"})
            assert await page.until("!!document.querySelector('input[type=password]') && !!document.querySelector('[data-testid=\"stFormSubmitButton\"] button')")
            found["/login"] = await page.js(CHECKS)
            await page.js("""(async (email, pw) => {
              const set = (el, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);
                                       el.dispatchEvent(new Event('input', {bubbles: true})); };
              const form = document.querySelector('[data-testid="stForm"]');
              set(form.querySelector('input[type=text], input[type=email]'), email); set(form.querySelector('input[type=password]'), pw);
              await new Promise(r => setTimeout(r, 600));
              document.querySelector('[data-testid="stFormSubmitButton"] button').click(); })(""" + json.dumps(EMAIL) + "," + json.dumps(password) + ")")
            assert await page.until("!document.querySelector('input[type=password]') && !!document.querySelector('[data-testid=\"stSidebar\"] a[href]')", 60), "not signed in"
            await page.settle()
            for name in PAGES:
                if name != "home":
                    assert await page.js(f"{OPEN}({json.dumps(name)})"), f"no link to {name}"
                    assert await page.until(f"location.pathname === '/{name}'", 30), f"did not reach {name}"
                await page.settle()
                found[name] = await page.js(CHECKS)
    finally:
        browser.kill()
        browser.wait(10)
    return found


@pytest.mark.parametrize(("width", "height", "mobile"), [(1440, 900, False), (390, 844, True)], ids=["desktop", "phone"])
def test_buttons_stay_on_one_line_and_fields_have_one_border(app, tmp_path, width, height, mobile):
    url, password = app
    profile = tmp_path / "profile"
    profile.mkdir()
    try:
        found = asyncio.run(_check(url, password, width, height, mobile, profile))
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    assert found, "no page was checked"
    assert sum(r["fields"] for r in found.values()) > 20 and sum(r["buttons"] for r in found.values()) > 40  # the checks saw the forms
    wrapped = {page: r["wrapped"] for page, r in found.items() if r["wrapped"]}
    overflowing = {page: r["overflowing"] for page, r in found.items() if r["overflowing"]}
    doubled = {page: r["doubled"] for page, r in found.items() if r["doubled"]}
    assert not wrapped, f"button labels wrap onto a second line: {wrapped}"
    assert not overflowing, f"buttons stick out of their column: {overflowing}"
    assert not doubled, f"form fields with more than one border: {doubled}"
    sideways = [page for page, r in found.items() if r.get("sideways")]
    assert not sideways, f"pages that scroll sideways: {sideways}"
