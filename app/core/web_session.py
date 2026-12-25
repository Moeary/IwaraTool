"""The HTTP session for Iwara and Hanime1, whose pages and APIs stand behind Cloudflare.

Cloudflare tells a client by the first thing it says (the TLS greeting) and by its User-Agent, and on some networks it
challenges one that is no browser.  ``new_session()`` is an ordinary ``requests.Session`` whose HTTPS requests for an
answer read whole go through curl_cffi, which greets as Chrome does.  Files (``stream=True``) stay with requests:
curl_cffi takes an answer in however slowly it is read, so a film would pile up in memory, and the hosts that serve
files do not ask who is there.  Where there is no curl_cffi (32-bit ARM, the WebAssembly page), everything goes through
requests, under a browser's User-Agent.
"""
from __future__ import annotations

import http.client
import io
import os
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from requests.cookies import extract_cookies_to_jar
from requests.structures import CaseInsensitiveDict
from requests.utils import default_headers, get_encoding_from_headers, prepend_scheme_if_needed, select_proxy

try:
    import curl_cffi
    from curl_cffi import requests as curl
    from curl_cffi.curl import CURL_WRITEFUNC_ERROR
    _WHY_NOT = ""
except Exception as exc:  # no build for this device, or its library does not load
    curl_cffi = curl = None
    _WHY_NOT = f"{type(exc).__name__}: {exc}"

# What requests says it is when curl_cffi is not asked.
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/150.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def description() -> str:
    """Which client greets the sites, for the diagnostic report."""
    return f"curl_cffi {curl_cffi.__version__} (as Chrome)" if curl else f"requests ({_WHY_NOT})"


class TooLarge(requests.RequestException):
    """An answer longer than its session takes (``new_session(limit=...)``)."""


def _too_large(request: requests.PreparedRequest) -> TooLarge:
    return TooLarge("the answer is longer than the session takes", request=request)


class _Read(io.BytesIO):
    """``Response.raw`` of an answer already read whole: requests takes the cookies from it."""

    def __init__(self, body: bytes, headers: http.client.HTTPMessage):
        super().__init__(body)
        self._original_response = SimpleNamespace(msg=headers)


def _response(reply, content: bytes, request: requests.PreparedRequest, adapter: HTTPAdapter) -> requests.Response:
    """curl_cffi's reply as the ``Response`` requests would have built."""
    headers, message = CaseInsensitiveDict(), http.client.HTTPMessage()
    reply.headers.encoding = "iso-8859-1"  # as http.client reads them, which requests counts on when it follows one
    for name, value in reply.headers.multi_items():
        value = value or ""
        message[name] = value  # adds another of the same name: each Set-Cookie counts
        headers[name] = f"{headers[name]}, {value}" if name in headers else value
    response = requests.Response()
    response.status_code = reply.status_code
    response.reason = reply.reason or http.client.responses.get(reply.status_code, "")  # HTTP/2 sends no words
    response.headers = headers
    response.encoding = get_encoding_from_headers(headers)
    response.url = request.url
    response.request = request
    response.connection = adapter
    response.raw = _Read(content, message)
    response._content, response._content_consumed = content, True
    extract_cookies_to_jar(response.cookies, request, response.raw)
    return response


def _failure(error: Exception, request: requests.PreparedRequest) -> requests.RequestException:
    """curl's error as the one requests would raise: retries and the words for the user go by its kind."""
    message = str(error).split(". See https://curl.se")[0]
    ours, theirs = curl.exceptions, requests.exceptions
    if isinstance(error, ours.ProxyError) or " over proxy " in message:
        kind = theirs.ProxyError
    elif isinstance(error, ours.SSLError):
        kind = theirs.SSLError
    elif isinstance(error, ours.Timeout):
        kind = theirs.ConnectTimeout if "Connection timed out" in message else theirs.ReadTimeout
    elif isinstance(error, ours.IncompleteRead):
        kind = theirs.ChunkedEncodingError
    elif isinstance(error, ours.InvalidSchema):
        kind = theirs.InvalidSchema
    elif isinstance(error, ours.InvalidURL):
        kind = theirs.InvalidURL
    else:
        kind = theirs.ConnectionError
    return kind(message, request=request)


class _Adapter(HTTPAdapter):
    """requests' adapter, which stops an answer that is to be read whole once it passes ``limit`` bytes (0: none)."""

    def __init__(self, limit: int = 0):
        super().__init__()
        self._limit = limit

    def send(self, request, stream=False, **options):
        if stream or not self._limit:
            return super().send(request, stream=stream, **options)
        response = super().send(request, stream=True, **options)
        body = bytearray()
        for chunk in response.iter_content(65536):  # counted as it is unpacked
            body += chunk
            if len(body) > self._limit:
                response.close()
                raise _too_large(request)
        response._content = bytes(body)
        return response


class ChromeAdapter(_Adapter):
    """Sends what is read whole through curl_cffi, everything else as requests does."""

    def __init__(self, schemes: tuple[str, ...] = ("https",), limit: int = 0):
        super().__init__(limit)
        self._schemes = schemes
        self._curl = None
        self._curl_lock = threading.Lock()

    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        # curl takes a folder of certificates (REQUESTS_CA_BUNDLE may name one) for a file: requests does not.
        folder = isinstance(verify, str) and os.path.isdir(verify)
        if stream or folder or urlsplit(request.url).scheme not in self._schemes:
            for name, value in {**default_headers(), **BROWSER_HEADERS}.items():
                request.headers.setdefault(name, value)
            return super().send(request, stream=stream, timeout=timeout, verify=verify, cert=cert, proxies=proxies)
        proxy = select_proxy(request.url, proxies)  # requests has read the system's and the environment's
        body = request.body.read() if hasattr(request.body, "read") else request.body
        if isinstance(timeout, (int, float)):
            timeout = (timeout, timeout)  # curl_cffi's one number is for the whole transfer, requests' for each step
        received, over = io.BytesIO(), []

        def take(chunk: bytes) -> int:  # what has arrived, already unpacked
            if received.tell() + len(chunk) <= self._limit:
                return received.write(chunk)
            over.append(True)
            return CURL_WRITEFUNC_ERROR  # stops the transfer

        try:
            reply = self._session().request(
                request.method, request.url, headers=dict(request.headers), data=body, timeout=timeout,
                proxies={"all": prepend_scheme_if_needed(proxy, "http") if proxy else ""},  # "": none of curl's own
                verify=verify, cert=cert, allow_redirects=False, quote=False,  # requests follows; a URL may be signed
                content_callback=take if self._limit else None)
        except curl_cffi.CurlError as exc:
            raise (_too_large(request) if over else _failure(exc, request)) from exc
        return _response(reply, received.getvalue() if self._limit else reply.content, request, self)

    def _session(self):
        """curl_cffi's session, a handle per thread; its cookies stay in the requests session."""
        with self._curl_lock:
            if self._curl is None:
                # NOPROXY "": libcurl would otherwise read NO_PROXY itself and go round the proxy it was given.
                self._curl = curl.Session(impersonate="chrome", trust_env=False, discard_cookies=True,
                                          curl_options={curl_cffi.CurlOpt.NOPROXY: ""})
            return self._curl

    def close(self):
        super().close()
        with self._curl_lock:
            session, self._curl = self._curl, None
        if session is not None:
            session.close()


def new_session(limit: int = 0) -> requests.Session:
    """A ``requests.Session`` the sites take for a browser's.

    With a ``limit``, an answer that is read whole raises ``TooLarge`` as soon as it passes that many bytes.
    """
    session = requests.Session()
    if curl is None:
        session.headers.update(BROWSER_HEADERS)
        if not limit:
            return session
        adapter = _Adapter(limit)
    else:
        session.headers.clear()  # what stood here would take the place of Chrome's own, and of their order
        adapter = ChromeAdapter(limit=limit)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session
