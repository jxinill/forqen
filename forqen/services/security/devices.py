"""A short, readable device name for a session ("Edge on Windows", "Chrome on Android") from the browser's User-Agent.

Only this short name is stored (sessions.device), never the full User-Agent string: enough for a person to recognise
where they are signed in, nothing more.
"""

from __future__ import annotations

BROWSERS = (("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser/", "Samsung Internet"), ("Firefox/", "Firefox"),
            ("FxiOS/", "Firefox"), ("CriOS/", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))  # fmt: skip
SYSTEMS = (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Mac OS X", "Mac"),
           ("CrOS", "ChromeOS"), ("Linux", "Linux"))  # fmt: skip


def device_name(user_agent: str | None) -> str:
    """"Edge on Windows"; "Chrome" or "Windows" when only one is known; "" when nothing is."""
    ua = user_agent or ""
    browser = next((name for mark, name in BROWSERS if mark in ua), "")
    system = next((name for mark, name in SYSTEMS if mark in ua), "")
    if browser and system:
        return f"{browser} on {system}"
    return browser or system


def is_phone(device: str) -> bool:
    return any(word in device for word in ("Android", "iPhone"))


__all__ = ["device_name", "is_phone"]
