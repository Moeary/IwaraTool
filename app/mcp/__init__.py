"""MCP server: lets an AI agent manage the app (off unless turned on in Settings → System).

==================  =======================================================
``protocol``        JSON-RPC over Streamable HTTP, without a web framework
``desktop``         the desktop app's own listener, on 127.0.0.1 only
``app/server/mcp``  the same endpoint on the NAS / web server, at ``/mcp``
``access``          the on/off switch, the token agents send, GitHub access
``tools``           what an agent can do; ``jobs`` runs the long ones
``host``            what only the running interface can do (site sign-ins)
``issues``          bug reports on GitHub
==================  =======================================================

Not on phones and not on the WebAssembly page.
"""
