"""Everything an agent can do, one module per part of the app."""
from __future__ import annotations

from ..registry import REGISTRY, call, listing
from . import status, accounts, downloads, subscriptions, repair, library, support  # noqa: F401  (they register themselves)

__all__ = ["REGISTRY", "call", "listing"]
