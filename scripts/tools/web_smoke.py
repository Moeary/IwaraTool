"""Smoke-test the WebAssembly page: serve a built site, open it in headless Chrome and connect a fake relay.

    pixi run python scripts/tools/web_smoke.py build/flet-out/web [--shot web.png] [--timeout 180]

The fake relay answers every Iwara API call with an empty list, so the page
gets past the relay screen and mounts the whole interface without network.
Fails when Python logs a traceback, the page throws, or the interface does
not start in time.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import websockets

KEY = "smoke-key"
STARTED = "starting (browser interface)"
SIZE = (1280, 800)
# Where the relay screen puts its fields at 1280×800 (a centred 460-wide column).
URL_FIELD, KEY_FIELD, CONNECT = (560, 377), (540, 439), (447, 493)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        pass


class FakeRelay(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        pass

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin") or "*")
        self.send_header("Access-Control-Allow-Headers", "authorization, x-version, x-site, content-type, x-relay-key")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _answer(self) -> None:
        if self.headers.get("X-Relay-Key") != KEY and f"relay_key={KEY}" not in self.path:
            self.send_response(401)
            self._cors()
            self.end_headers()
            return
        if not self.path.startswith("/api."):
            self.send_response(404)
            self._cors()
            self.end_headers()
            return
        body = json.dumps({"count": 0, "limit": 32, "page": 0, "results": []}).encode()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = do_PUT = do_DELETE = _answer  # noqa: N815


def serve(handler, port: int) -> http.server.ThreadingHTTPServer:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def chrome_binary() -> str:
    for name in (os.environ.get("CHROME", ""), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if name and (shutil.which(name) or Path(name).is_file()):
            return shutil.which(name) or name
    raise SystemExit("Chrome not found (set CHROME)")


async def drive(debug_port: int, site: str, relay: str, shot: str, timeout: float) -> list[str]:
    for _ in range(100):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json"))
            target = next(t for t in tabs if t["type"] == "page")
            break
        except Exception:
            time.sleep(0.2)
    else:
        raise SystemExit("Chrome did not start")
    logs: list[str] = []
    async with websockets.connect(target["webSocketDebuggerUrl"], max_size=50_000_000) as ws:
        counter = 0
        replies: dict[int, dict] = {}

        def note(message: dict) -> None:
            method = message.get("method")
            if method == "Runtime.consoleAPICalled":
                logs.append(" ".join(str(a.get("value", a.get("description", ""))) for a in message["params"]["args"]))
            elif method == "Runtime.exceptionThrown":
                logs.append("EXCEPTION " + json.dumps(message["params"]["exceptionDetails"])[:800])

        async def pump(seconds: float) -> None:
            end = time.monotonic() + seconds
            while (left := end - time.monotonic()) > 0:
                try:
                    message = json.loads(await asyncio.wait_for(ws.recv(), timeout=left))
                except asyncio.TimeoutError:
                    return
                note(message)
                if "id" in message:
                    replies[message["id"]] = message

        async def call(method: str, **params) -> dict:
            nonlocal counter
            counter += 1
            await ws.send(json.dumps({"id": counter, "method": method, "params": params}))
            while counter not in replies:
                await pump(0.5)
            return replies.pop(counter).get("result", {})

        async def wait_for(text: str, seconds: float) -> bool:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if any(text in line for line in logs):
                    return True
                await pump(1)
            return False

        async def click(x: int, y: int) -> None:
            for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
                await call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
            await pump(0.8)

        await call("Runtime.enable")
        await call("Emulation.setDeviceMetricsOverride", width=SIZE[0], height=SIZE[1], deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=site)
        if not await wait_for("Loaded openssl, sqlite3, ssl", timeout):
            raise SystemExit("Pyodide did not load SQLite\n" + "\n".join(logs))
        await pump(8)  # the relay screen draws
        await click(*URL_FIELD)
        await call("Input.insertText", text=relay)
        await click(*KEY_FIELD)
        await call("Input.insertText", text=KEY)
        await click(*CONNECT)
        started = await wait_for(STARTED, timeout)
        await pump(15)  # Home mounts and asks the fake relay for its rows
        data = await call("Page.captureScreenshot", format="png")
        Path(shot).write_bytes(base64.b64decode(data["data"]))
        if not started:
            raise SystemExit("The interface did not start\n" + "\n".join(logs))
    return logs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("site", type=Path, help="the built site (build/flet-out/web)")
    parser.add_argument("--shot", default="web-smoke.png")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()
    if not (args.site / "index.html").is_file():
        raise SystemExit(f"No index.html in {args.site}")
    site_port, relay_port, debug_port = free_port(), free_port(), free_port()
    servers = [serve(functools.partial(Quiet, directory=str(args.site)), site_port), serve(FakeRelay, relay_port)]
    profile = tempfile.mkdtemp(prefix="iwaratool-web-smoke-")
    chrome = subprocess.Popen(
        [chrome_binary(), "--headless=new", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}",
         "--no-first-run", "--no-sandbox", f"--window-size={SIZE[0]},{SIZE[1]}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        logs = asyncio.run(drive(debug_port, f"http://127.0.0.1:{site_port}/", f"http://127.0.0.1:{relay_port}",
                                 args.shot, args.timeout))
    finally:
        chrome.terminate()
        chrome.wait(timeout=10)
        for server in servers:
            server.shutdown()
        shutil.rmtree(profile, ignore_errors=True)
    print("\n".join(logs))
    problems = [line for line in logs if "Traceback" in line or line.startswith("EXCEPTION")]
    if problems:
        print("\nProblems:\n" + "\n".join(problems), file=sys.stderr)
        return 1
    print(f"\nThe WebAssembly page started; screenshot in {args.shot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
