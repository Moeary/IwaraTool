"""app.startup: a start that brings no window says why in the log.

The failing starts run the real main.py as a packaged app does: inside a handler that keeps the error to itself.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from pathlib import Path

from app import startup

ROOT = Path(__file__).resolve().parents[3]

AS_PACKAGED = textwrap.dedent(
    """
    import runpy, sys
    sys.argv = ["main.py"]
    try:
        runpy.run_path("main.py", run_name="__main__")
    except Exception:
        print("kept to itself")
    """
)


class FailedStartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.data, self.temp, self.modules = (self.folder / name for name in ("data", "temp", "modules"))
        self.temp.mkdir()
        self.modules.mkdir()

    def start(self, code: str = AS_PACKAGED) -> str:
        """Run ``code`` in the project; returns what it printed."""
        env = dict(os.environ, IWARATOOL_DATA_DIR=str(self.data), IWARATOOL_DOWNLOAD_DIR=str(self.folder / "dl"),
                   PYTHONPATH=os.pathsep.join([str(self.modules), str(ROOT)]), PYTHONIOENCODING="utf-8",
                   **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.temp)))
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return done.stdout

    def test_a_part_that_cannot_be_loaded(self):
        (self.modules / "flet.py").write_text('raise ImportError("a library is missing")', encoding="utf-8")
        self.assertIn("kept to itself", self.start())
        log = (self.data / "logs" / "iwaratool.log").read_text(encoding="utf-8")
        self.assertIn("IwaraTool ", log.splitlines()[0])
        self.assertIn(str(self.data), log.splitlines()[0])
        self.assertIn("CRITICAL", log)
        self.assertIn("Loading the app failed (last step: the log was opened)", log)
        self.assertEqual(log.count("ImportError: a library is missing"), 1)

    def test_a_part_that_never_finishes_loading(self):
        (self.modules / "flet.py").write_text('import time\ntime.sleep(1.5)\nraise ImportError("late")', encoding="utf-8")
        self.start("from app import startup\nstartup.watch.__defaults__ = (0.2,)\n" + AS_PACKAGED)
        log = (self.data / "logs" / "iwaratool.log").read_text(encoding="utf-8")
        self.assertIn("No window after 0 s (last step: the log was opened)", log)
        self.assertIn("time.sleep(1.5)", log)

    def test_a_data_folder_that_cannot_be_written(self):
        self.data.write_text("a file is in the way", encoding="utf-8")
        self.assertIn("kept to itself", self.start())
        log = (self.temp / "IwaraTool-logs" / "iwaratool.log").read_text(encoding="utf-8")
        self.assertIn(f"The log cannot be written to {self.data / 'logs'}", log)
        self.assertIn("Loading the app failed", log)

    def test_an_error_flet_only_prints_and_the_folder_in_use(self):
        printed = self.start(textwrap.dedent(
            """
            import logging, os
            from app import logging_setup, startup
            startup.open_log()
            os.chdir(os.path.expanduser("~"))
            try:
                raise ValueError("the first page")
            except ValueError:
                logging.getLogger("flet").error("Unhandled error in main() handler", exc_info=True)
            print(logging_setup.log_dir())
            """
        ))
        self.assertEqual(Path(printed.strip()), self.data / "logs")
        self.assertIn("ValueError: the first page", (self.data / "logs" / "iwaratool.log").read_text(encoding="utf-8"))


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(startup.window_up)
        self.written = threading.Event()
        self.records: list[logging.LogRecord] = []
        handler = logging.Handler(logging.WARNING)
        handler.emit = lambda record: (self.records.append(record), self.written.set())
        startup.logger.addHandler(handler)
        self.addCleanup(startup.logger.removeHandler, handler)

    def test_a_start_that_never_ends_says_where_it_stands(self):
        startup.step("the app is loaded")
        startup.watch(0.05)
        self.assertTrue(self.written.wait(10))
        text = self.records[0].getMessage()
        self.assertIn("last step: the app is loaded", text)
        self.assertIn("each thread is doing:\nMainThread:", text)
        self.assertIn("test_a_start_that_never_ends_says_where_it_stands", text)

    def test_nothing_is_written_once_the_window_is_up(self):
        startup.watch(0.2)
        startup.window_up()
        self.assertFalse(self.written.wait(0.5))


if __name__ == "__main__":
    unittest.main()
