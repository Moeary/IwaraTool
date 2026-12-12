"""Check a real Hanime1 login: which cookies the site issues, how long they last, and the account pages.

    pixi run python scripts/tools/hanime_live_check.py            # password form (blocked by hCaptcha)
    pixi run python scripts/tools/hanime_live_check.py --window   # macOS sign-in window, signed in by hand
    pixi run python scripts/tools/hanime_live_check.py --recheck  # later: is the saved login still valid?

The form mode reads ``HANIME1_EMAIL`` (or ``HANIME1_ACCOUNT_EMAIL``) and
``HANIME1_PASSWORD_FILE`` (or ``HANIME1_ACCOUNT_PASSWORD``) from the
environment or the ignored ``.env``. ``--window`` opens the same sign-in window
as the app and keeps what it returns in the ignored ``tmp/hanime-session``
(mode 0600) for ``--recheck``. Prints cookie names and lifetimes only, never
their values. Read-only on the account. Uses a throw-away data folder.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAVED = ROOT / "tmp" / "hanime-session"
sys.path.insert(0, str(ROOT))


def _load_env() -> None:
    env = ROOT / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        name, sep, value = line.strip().partition("=")
        if sep and not name.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def _lifetime(cookie) -> str:
    if not cookie.expires:
        return "session (until the browser closes)"
    minutes = int((cookie.expires - time.time()) // 60)
    return f"{minutes} min" if minutes < 2880 else f"{minutes // 1440} days"


def _names(value: str) -> str:
    return ", ".join(sorted(part.strip().partition("=")[0] for part in value.split(";") if part.strip()))


def _save(value: str, since: int | None = None) -> None:
    SAVED.parent.mkdir(exist_ok=True)
    SAVED.touch(mode=0o600, exist_ok=True)
    os.chmod(SAVED, 0o600)
    SAVED.write_text(f"{since or int(time.time())}\n{value}\n", encoding="utf-8")


def _check(value: str, *, feeds: bool) -> str:
    """Sign in with ``value`` and return the stored form afterwards (rotated cookies included)."""
    from app.core.hanime1.account import Account

    user = Account(value, rating=lambda: "all")
    try:
        user.verify()
        print(f"Signed in as user #{user.user_id}.")
        if feeds:
            for tab in ("saves", "updates", "playlists"):
                print(f"  feed {tab}: {len(user.feed(tab).videos)} videos")
        return user.for_storage()
    finally:
        user.close()


def _form() -> int:
    email = (os.environ.get("HANIME1_EMAIL") or os.environ.get("HANIME1_ACCOUNT_EMAIL")
             or os.environ.get("HANIME1_ACCOUNT_NAME") or "").strip()
    secret = os.environ.get("HANIME1_PASSWORD_FILE", "").strip()
    password = (Path(secret).expanduser().read_text(encoding="utf-8").strip()
                if secret and Path(secret).expanduser().is_file()
                else os.environ.get("HANIME1_ACCOUNT_PASSWORD", "").strip())
    if not email or not password:
        print("Set HANIME1_EMAIL (or HANIME1_ACCOUNT_EMAIL) and HANIME1_PASSWORD_FILE "
              "(or HANIME1_ACCOUNT_PASSWORD) in .env first.")
        return 2

    import cloudscraper

    from app.core.hanime1 import ROOT as SITE
    from app.core.hanime1.account import credentials
    from app.core.hanime1.network import page_proxies

    web = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows", "mobile": False})
    web.trust_env = False
    web.proxies = page_proxies(SITE)
    form = web.get(SITE + "/login", timeout=25)
    token = re.search(r'name="_token" value="([^"]+)"', form.text)
    if form.status_code != 200 or not token:
        print(f"Login page unavailable (HTTP {form.status_code}).")
        return 1
    if "h-captcha" in form.text:
        print("The login form requires hCaptcha: a script cannot sign in. Use --window.")
        return 1
    reply = web.post(SITE + "/login", data={"_token": token.group(1), "email": email, "password": password,
                                            "remember": "on"},  # Laravel reads it without a checkbox
                     headers={"Referer": SITE + "/login", "Origin": SITE}, allow_redirects=False, timeout=25)
    print(f"POST /login -> HTTP {reply.status_code}, Location path: "
          f"{reply.headers.get('Location', '').replace(SITE, '') or '-'}")
    print("Cookies after sign-in:")
    for cookie in web.cookies:
        if cookie.domain.lstrip(".") == "hanime1.me":
            print(f"  {cookie.name:<60} {_lifetime(cookie)}")
    header = "; ".join(f"{c.name}={c.value}" for c in web.cookies if c.domain.lstrip(".") == "hanime1.me")
    print("Kept for storage:", ", ".join(sorted(credentials(header))))
    _check(_check(header, feeds=True), feeds=False)
    print("Stored form alone signs in again: yes")
    return 0


def _window() -> int:
    if sys.platform != "darwin":
        print("--window needs macOS.")
        return 2
    from app.core.hanime1.account import credentials
    from app.ui.platform.hanime_login import open_window

    print("Sign in in the window that opens, then choose Done.")
    value = asyncio.run(open_window())
    if not value:
        print("The window returned nothing (cancelled).")
        return 1
    print("The window returned:", _names(value))
    kept = credentials(value)
    if not any(name.startswith("remember_web_") for name in kept):
        print("No remember_web cookie: the login lasts while the two-hour session keeps being used.")
    stored = _check(value, feeds=True)
    _save(stored)
    print(f"Saved for --recheck ({SAVED.relative_to(ROOT)}, mode 0600).")
    return 0


def _recheck() -> int:
    if not SAVED.is_file():
        print("Nothing saved yet. Run --window first.")
        return 2
    saved_at, value = SAVED.read_text(encoding="utf-8").split("\n", 2)[:2]
    print(f"Saved {int((time.time() - int(saved_at)) // 60)} min ago with:", _names(value))
    from app.core.hanime1.social import SignInRequired

    try:
        stored = _check(value, feeds=False)
    except SignInRequired:
        print("The saved login has expired.")
        return 1
    _save(stored, int(saved_at))  # keep the sign-in time, so the age keeps counting from it
    print("Still signed in. Saved the renewed cookies:", _names(stored))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--window", action="store_true")
    mode.add_argument("--recheck", action="store_true")
    args = parser.parse_args()
    _load_env()
    os.environ["IWARATOOL_DATA_DIR"] = tempfile.mkdtemp(prefix="iwaratool-hanime-check-")
    from app.config import app_config

    app_config.hanime1_enabled = True
    return _window() if args.window else _recheck() if args.recheck else _form()


if __name__ == "__main__":
    raise SystemExit(main())
