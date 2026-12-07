"""Hand downloads and the library to an IwaraTool server on a NAS.

A desktop or Android app (or the WebAssembly page) can connect to a server
started with ``main.py --web`` / the Docker image.  The server's password
pairs the device once (``POST /api/v1/pair`` → a token kept in
``nas_backend.json``); after that the waiting list, the download queue and
the library are the server's: the device sends what to download, shows the
server's progress, and plays the server's files through ``/media``.
Subscriptions, settings, search and browsing stay on each device.

``connection.active()`` is the server's manager (``client.RemoteManager``)
or None when downloads stay on this device.
"""
