"""Smoke-test the WebAssembly page: serve a built site and open it in headless Chrome.

    pixi run python scripts/tools/web_smoke.py build/flet-out/web [--shot web.png] [--timeout 180]

Without a NAS the page starts in its offline demo (app/browser/demo.py), so
the whole interface mounts and Home fills with made-up posts, no network
needed beyond Pyodide's CDN.  Fails when Python logs a traceback, the page
throws, or the interface does not start in time.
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

STARTED = "starting (browser interface"  # app.bootstrap's first log line, which goes on inside the bracket
SIZE = (1280, 800)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        pass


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


async def drive(debug_port: int, site: str, shot: str, timeout: float) -> list[str]:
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

        await call("Runtime.enable")
        await call("Emulation.setDeviceMetricsOverride", width=SIZE[0], height=SIZE[1], deviceScaleFactor=1, mobile=False)
        await call("Page.navigate", url=site)
        started = await wait_for(STARTED, timeout)
        await pump(15)  # Home mounts and fills its rows from the demo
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
    site_port, debug_port = free_port(), free_port()
    servers = [serve(functools.partial(Quiet, directory=str(args.site)), site_port)]
    profile = tempfile.mkdtemp(prefix="iwaratool-web-smoke-")
    chrome = subprocess.Popen(
        [chrome_binary(), "--headless=new", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}",
         "--no-first-run", "--no-sandbox", f"--window-size={SIZE[0]},{SIZE[1]}", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        logs = asyncio.run(drive(debug_port, f"http://127.0.0.1:{site_port}/", args.shot, args.timeout))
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
