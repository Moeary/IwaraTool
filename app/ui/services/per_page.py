"""State kept for each page: in server mode every browser tab is a page of its own."""
from __future__ import annotations

import weakref


def for_page(table: dict, page, empty):
    """``table``'s entry for ``page``, created (and dropped with the page) on first use."""
    key = id(page)
    if key not in table:
        table[key] = empty()
        try:
            weakref.finalize(page, table.pop, key, None)
        except TypeError:  # an object without weak references (tests)
            pass
    return table[key]
