"""Where ``flet build linux`` looks for the libraries its own libraries need.

serious_python_linux 6.2.0 ships a libncursesw.so.6 without symbol versions in python/lib, which is on the
program's link path: ld takes it for the one libcaca (under libmpv) was built against, finds none of that
one's versioned symbols and fails.  With the system's folder looked in first the link is whole.  Remove this
once serious_python keeps that file off the link path.
"""
from __future__ import annotations

import platform


def environment(environ, machine: str = "") -> dict:
    """``environ`` with the system's library folder (Debian's and Ubuntu's) named in ``LDFLAGS``."""
    flag = f"-Wl,-rpath-link,/usr/lib/{machine or platform.machine()}-linux-gnu"
    return dict(environ, LDFLAGS=f"{environ.get('LDFLAGS', '')} {flag}".strip())
