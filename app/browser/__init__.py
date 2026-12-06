"""The WebAssembly page: IwaraTool's Python running inside the browser (Pyodide).

``pixi run build --platform web`` makes a static site (``flet build web``);
any static host can serve it and nothing of IwaraTool runs on a server.  The
browser imposes limits the desktop app does not have, and this package
bridges them:

- ``relay``: the Iwara API and image host answer cross-origin requests only
  from ``https://www.iwara.tv``, so every request goes through a relay the
  user names — the Docker server (``IWARATOOL_WEB_RELAY_KEY``) or the
  Cloudflare Worker in ``scripts/relay/cloudflare-worker.js``;
- ``runtime``: Pyodide cannot start threads; thread pools run their work in
  place, timers use the event loop, background loops are not started, and
  ``requests`` is pointed at the relay;
- ``storage``: settings, history of searches and subscriptions live in the
  browser's IndexedDB (an IDBFS folder synced every few seconds);
- ``boot``: start-up — load SQLite, mount the storage, ask for the relay
  once, then mount the usual interface with the pages that need files
  (downloads, library, rules, repair, tools) left out.

Videos play straight from Iwara's CDN (signed links need no headers).
"""
