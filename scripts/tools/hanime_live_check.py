"""Check a real Hanime1 login: which cookies the site issues, how long they last, and the account pages.

    pixi run python scripts/tools/hanime_live_check.py

Reads ``HANIME1_EMAIL`` (or ``HANIME1_ACCOUNT_NAME``) and ``HANIME1_PASSWORD_FILE``
(a file holding only the password; or ``HANIME1_ACCOUNT_PASSWORD``) from the
environment or the repository's ignored ``.env``. Prints
cookie names and lifetimes only, never their values. Read-only on the account:
it signs in (asking Laravel to remember the login), reads the profile, saves
and feeds, then signs in again with the stored form alone to confirm that it is
enough. Uses a throw-away data folder.

To see what the macOS sign-in window returns (names only), after one dev run:
    build/dev-client/login-*/HanimeSignIn zh | tr ';' '\n' | cut -d= -f1
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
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


def main() -> int:
    _load_env()
    email = (os.environ.get("HANIME1_EMAIL") or os.environ.get("HANIME1_ACCOUNT_NAME") or "").strip()
    secret = os.environ.get("HANIME1_PASSWORD_FILE", "").strip()
    password = (Path(secret).expanduser().read_text(encoding="utf-8").strip()
                if secret and Path(secret).expanduser().is_file()
                else os.environ.get("HANIME1_ACCOUNT_PASSWORD", "").strip())
    if not email or not password:
        print("Set HANIME1_EMAIL (or HANIME1_ACCOUNT_NAME) and HANIME1_PASSWORD_FILE "
              "(or HANIME1_ACCOUNT_PASSWORD) in .env first.")
        return 2
    os.environ["IWARATOOL_DATA_DIR"] = tempfile.mkdtemp(prefix="iwaratool-hanime-check-")

    import cloudscraper

    from app.config import app_config
    from app.core.hanime1 import ROOT as SITE
    from app.core.hanime1.account import Account, credentials
    from app.core.hanime1.network import page_proxies

    app_config.hanime1_enabled = True
    web = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows", "mobile": False})
    web.trust_env = False
    web.proxies = page_proxies(SITE)
    form = web.get(SITE + "/login", timeout=25)
    token = re.search(r'name="_token" value="([^"]+)"', form.text)
    if form.status_code != 200 or not token:
        print(f"Login page unavailable (HTTP {form.status_code}).")
        return 1
    reply = web.post(SITE + "/login", data={"_token": token.group(1), "email": email, "password": password,
                           # Laravel reads this even though the page has no checkbox for it.
                           "remember": "on"},
                     headers={"Referer": SITE + "/login", "Origin": SITE}, allow_redirects=False, timeout=25)
    print(f"POST /login -> HTTP {reply.status_code}, Location path: "
          f"{reply.headers.get('Location', '').replace(SITE, '') or '-'}")
    print("Cookies after sign-in:")
    for cookie in web.cookies:
        if cookie.domain.lstrip(".") == "hanime1.me":
            print(f"  {cookie.name:<60} {_lifetime(cookie)}")
    header = "; ".join(f"{c.name}={c.value}" for c in web.cookies if c.domain.lstrip(".") == "hanime1.me")
    kept = credentials(header)
    print("Kept for storage:", ", ".join(sorted(kept)))
    if not any(name.startswith("remember_web_") for name in kept):
        print("No remember_web cookie: a saved login lasts only as long as the session cookie.")

    user = Account(header, rating=lambda: "all")
    try:
        user.verify()
        print(f"Signed in as user #{user.user_id}.")
        for tab in ("saves", "updates", "playlists"):
            page = user.feed(tab)
            print(f"  feed {tab}: {len(page.videos)} videos")
        stored = user.for_storage()
    finally:
        user.close()
    again = Account(stored, rating=lambda: "all")
    try:
        again.verify()
        print("Stored form alone signs in again: yes")
    finally:
        again.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
