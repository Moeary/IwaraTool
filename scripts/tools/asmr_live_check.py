"""Check the live ASMR.one API against what IwaraTool reads from it.

    pixi run python scripts/tools/asmr_live_check.py            # every mirror, lists, one work and its files
    pixi run python scripts/tools/asmr_live_check.py RJ01683351 # a chosen work

Read-only and anonymous; uses a throw-away data folder. Prints counts and the
fields the app depends on, so a change on the site shows up before users see it.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main(argv: list[str]) -> int:
    os.environ.setdefault("IWARATOOL_DATA_DIR", tempfile.mkdtemp(prefix="asmr-check-"))
    from app.config import app_config
    from app.core import asmr
    from app.core.asmr import client, tree

    app_config.asmr_enabled = True
    failures = 0

    def check(name: str, func) -> object:
        nonlocal failures
        try:
            value = func()
        except Exception as exc:  # report and keep going: one broken endpoint should not hide the others
            failures += 1
            print(f"FAIL {name}: {exc}")
            return None
        shown = len(value) if isinstance(value, (list, tuple)) else value if isinstance(value, (str, int, float)) else "ok"
        print(f"ok   {name}: {shown}")
        return value

    for base in asmr.MIRRORS:
        check(f"health {base}", lambda base=base: f"{client.ping(base):.2f}s")
    page = check("works (newest)", lambda: client.works(page_size=5).total)
    check("popular", lambda: client.popular(page_size=5).works)
    check("search $age:general$", lambda: client.search("$age:general$", page_size=1).total)
    check("tags", client.tags)
    check("circles", lambda: client.people("circles"))
    check("voice actors", lambda: client.people("vas"))
    code = next((arg for arg in argv if asmr.work_id_from_code(arg)), "RJ401391")
    work_id = asmr.work_id_from_code(code)
    work = check(f"work {code}", lambda: client.work(work_id))
    if work is not None:
        print(f"     {work.code} · {work.age} · {work.circle.name if work.circle else '-'} · "
              f"{len(work.tags)} tags · cover={bool(work.cover)}")
        nodes = check("tracks", lambda: client.tracks(work_id)) or ()
        main = tree.main_folder(nodes)
        chosen = tree.default_selection(nodes)
        print(f"     main folder: {main.path if main else '-'} · default selection: {len(chosen)} files, "
              f"{tree.total_size(chosen) / 1e6:.0f} MB · audio with download links: "
              f"{sum(1 for node in chosen if node.is_audio and node.download_url)}")
        check("similar", lambda: client.similar(work_id).works)
    if page is None:
        failures += 1
    print("done" if not failures else f"{failures} check(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
