"""Web server mode: IwaraTool on a NAS or server, the interface in any browser.

    pixi run web                                  # http://127.0.0.1:8550
    IWARATOOL_WEB_PASSWORD=… pixi run web -- --host 0.0.0.0
    docker compose up -d                          # see docs/install/web.md

Python (downloads, aria2, ffmpeg, the library) runs where the server runs;
each browser tab is one Flet session showing the same app state.  Pieces:

- ``settings``: host, port, password and folders from the command line and
  ``IWARATOOL_WEB_*`` variables;
- ``auth``: the access password (a sign-in page and a signed cookie checked
  on every request, the WebSocket included);
- ``media``: ``/media/f`` serves downloaded files and covers, ``/media/s``
  streams Iwara videos through the stream proxy, ``/relay`` lets the
  WebAssembly page reach the Iwara API;
- ``app``: the FastAPI app around Flet's, and uvicorn.
"""
