"""The WebAssembly page: IwaraTool's Python running inside the browser (Pyodide).

``pixi run build --platform web`` makes a static site (``flet build web``);
any static host can serve it.  A page on another site cannot call Iwara
(its API answers cross-origin requests only from ``https://www.iwara.tv``)
nor a server on the visitor's network (mixed content, private network
access), so the page has two modes:

- the demo (``demo``): a made-up, offline Iwara to look around in;
- with the user's own IwaraTool server at an HTTPS address that lets the
  page's site in (``core/remote``, Settings → Downloads): Iwara requests go
  through the server's ``/relay`` (``relay``), so the page signs in, browses
  and plays real videos, and downloads and the library are the server's.

The rest bridges the browser's limits: ``runtime`` (no threads; ``requests``
pointed at the relay), ``storage`` (the NAS connection and settings kept in
IndexedDB; the demo's data stays in memory) and ``boot`` (start-up, the
pages left out).  Iwara videos play straight from its CDN (signed links
need no headers); the NAS's files through its signed ``/media`` links.
"""
