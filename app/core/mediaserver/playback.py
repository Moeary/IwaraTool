"""Playing an item from the server, telling the server how far it got, and marking items.

The built-in player gets the original file (a direct stream, ``static=true``) through the
program's loopback proxy, which opens it here with the account's headers: the token never goes
into an address the player or a log sees. Start, progress and stop reports keep the server's
"continue watching" and watched state in step; a stop near the end marks the item watched.
"""
from __future__ import annotations

import uuid
from urllib.parse import quote, urlencode, urljoin

from ...i18n import tr
from . import JELLYFIN, MediaServerError, SignInRequired, label, on_server, parse_key, server
from . import client
from .models import TICKS, Item

MAX_REDIRECTS = 5


def _source_id(item: Item) -> str:
    return item.sources[0].id if item.sources and item.sources[0].id else item.id


def stream_url(item: Item) -> str:
    """The item's original file on the server (no token in it)."""
    base = server(item.kind)
    if not base or not item.playable:
        raise MediaServerError(tr("This item cannot be played.", "此条目无法播放。", "この項目は再生できません。"))
    path = "Audio" if item.is_audio else "Videos"
    source = quote(_source_id(item), safe="")
    return f"{base}/{path}/{quote(item.id, safe='')}/stream?static=true&mediaSourceId={source}"


# What the server transcodes to when the original is too much for the network or the device:
# H.264 and stereo AAC in HLS segments (the loopback proxy rewrites each segment's address).
TRANSCODED = {"1080": (1920, 8_000_000), "720": (1280, 4_000_000), "480": (854, 1_500_000)}
SOURCE = "Source"
QUALITIES = (SOURCE, *TRANSCODED)


def qualities(item: Item) -> tuple[str, ...]:
    """What the player offers: the original first; transcoded videos besides (a track plays as it is)."""
    return (SOURCE,) if item.is_audio else QUALITIES


def transcode_url(item: Item, quality: str) -> str:
    """The server's HLS master playlist for ``quality`` (no token in it: the proxy's requests carry it)."""
    if quality not in TRANSCODED or item.is_audio:
        raise MediaServerError(tr("Unknown quality", "未知的画质", "不明な画質"))
    width, bitrate = TRANSCODED[quality]
    audio = 192_000
    params = {
        "MediaSourceId": _source_id(item), "DeviceId": client.device_id(), "PlaySessionId": uuid.uuid4().hex,
        "VideoCodec": "h264", "AudioCodec": "aac", "MaxWidth": width, "VideoBitrate": bitrate - audio,
        "AudioBitrate": audio, "MaxStreamingBitrate": bitrate, "TranscodingMaxAudioChannels": 2,
        "SegmentContainer": "ts", "MinSegments": 1, "BreakOnNonKeyFrames": "True",
    }
    return f"{server(item.kind)}/Videos/{quote(item.id, safe='')}/master.m3u8?{urlencode(params)}"


def stop_transcode(kind: str, url: str) -> None:
    """End the server's transcode behind a master playlist the player let go of (an original: nothing)."""
    from urllib.parse import parse_qs, urlsplit

    parts = urlsplit(str(url or ""))
    if not parts.path.endswith("/master.m3u8") or not on_server(kind, url):
        return
    session = (parse_qs(parts.query).get("PlaySessionId") or [""])[0]
    if session:
        client.request(kind, "DELETE", "/Videos/ActiveEncodings",
                       params={"DeviceId": client.device_id(), "PlaySessionId": session})


def stream_for(item: Item, quality: str) -> tuple[str, str]:
    """``(address, quality)``: the original unless a transcoded quality was picked."""
    if quality in TRANSCODED and not item.is_audio:
        return transcode_url(item, quality), quality
    return stream_url(item), SOURCE


def open_file(kind: str, url: str, *, headers: dict | None = None, proxies: dict | None = None, timeout: float = 30):
    """A streamed GET of a file on ``kind``'s server, with the account's headers on the server's own
    address only; each redirect is followed here, and none carries the token elsewhere."""
    signed = client.account(kind)
    if signed is None:
        raise SignInRequired()
    request_headers = {"Range": headers["Range"]} if headers and "Range" in headers else {}
    for _hop in range(MAX_REDIRECTS + 1):
        own = on_server(kind, url, signed.server)
        if not own and not url.startswith("https://"):
            raise MediaServerError(tr("The server sent the file elsewhere over plain http.",
                                      "服务器把文件重定向到了 http 的外部地址。",
                                      "サーバーがファイルを http の外部アドレスへ転送しました。"))
        sent = {**request_headers, **(client.auth_headers(kind, signed.token) if own else {})}
        try:
            response = client._session().get(url, headers=sent, stream=True, timeout=timeout, allow_redirects=False,
                                              proxies=client.proxies_for(url) if own else (proxies or {}))
        except Exception as exc:
            raise client._failure(kind, exc) from None
        if response.status_code not in (301, 302, 303, 307, 308):
            if response.status_code == 401 and own:
                response.close()
                raise SignInRequired()
            return response
        location = str(response.headers.get("Location") or "")
        response.close()
        if not location:
            break
        url = urljoin(url, location)
    raise MediaServerError(tr(f"Too many redirects from {label(kind)}", f"{label(kind)} 重定向次数过多",
                              f"{label(kind)} のリダイレクトが多すぎます"))


def stream_fetch(kind: str):
    def fetch(url, headers=None, proxies=None, timeout=30, **_kwargs):
        from . import enabled, disabled_message

        if not enabled(kind):  # turned off meanwhile: a stream still open stops here
            raise MediaServerError(disabled_message(kind))
        return open_file(kind, url, headers=headers, proxies=proxies, timeout=timeout)

    return fetch


# Subtitles ------------------------------------------------------------------------

def subtitles(item: Item) -> list[tuple[str, str]]:
    """``(stream index, label)`` of the text subtitles the server can hand over (embedded or beside the file)."""
    found = []
    for stream in item.sources[0].streams if item.sources else ():
        if stream.type == "Subtitle" and stream.text and stream.index >= 0:
            label = stream.title or stream.language or tr(f"Subtitle {stream.index}", f"字幕 {stream.index}",
                                                          f"字幕 {stream.index}")
            if stream.external and not stream.title:
                label += tr(" (file)", "（外挂）", "（外部）")
            found.append((str(stream.index), label))
    return found


def subtitle_text(item: Item, index: str) -> str:
    """One subtitle stream as SRT text (the server converts ASS, VTT and embedded ones)."""
    if not index.isdigit() or index not in dict(subtitles(item)):
        raise MediaServerError(tr("Unknown subtitle", "未知的字幕", "不明な字幕"))
    source = quote(_source_id(item), safe="")
    tail = f"{index}/0/Stream.srt" if item.kind == JELLYFIN else f"{index}/Stream.srt"
    url = f"{server(item.kind)}/Videos/{quote(item.id, safe='')}/{source}/Subtitles/{tail}"
    response = open_file(item.kind, url, timeout=30)
    try:
        if response.status_code != 200:
            raise MediaServerError(f"{label(item.kind)} HTTP {response.status_code}")
        data = response.raw.read(8 * 1024 * 1024 + 1, decode_content=True)
    finally:
        response.close()
    if len(data) > 8 * 1024 * 1024:
        raise MediaServerError(tr("The subtitle file is too large.", "字幕文件过大。", "字幕ファイルが大きすぎます。"))
    for encoding in ("utf-8-sig", "gb18030", "shift_jis", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


# Reports --------------------------------------------------------------------------

def _report(kind: str, path: str, body: dict, signed=None) -> None:
    """``signed``: the account the play began under; once another is in use, nothing is sent."""
    if signed is not None and client.account(kind) is not signed:
        return
    client.request(kind, "POST", path, body=body, signed=signed)


def _body(item: Item, position_ms: int, paused: bool = False) -> dict:
    return {"ItemId": item.id, "MediaSourceId": _source_id(item), "PositionTicks": max(0, int(position_ms)) * (TICKS // 1000),
            "IsPaused": bool(paused), "CanSeek": True, "PlayMethod": "DirectStream"}


def report_start(item: Item, position_ms: int = 0, signed=None) -> None:
    _report(item.kind, "/Sessions/Playing", _body(item, position_ms), signed)


def report_progress(item: Item, position_ms: int, paused: bool = False, signed=None) -> None:
    _report(item.kind, "/Sessions/Playing/Progress", {**_body(item, position_ms, paused), "EventName": "TimeUpdate"},
            signed)


def report_stop(item: Item, position_ms: int, signed=None) -> None:
    _report(item.kind, "/Sessions/Playing/Stopped", _body(item, position_ms), signed)
    client.drop(item.kind, ("item", item.id))


# Marks ----------------------------------------------------------------------------

def _mark(kind: str, item_id: str, what: str, on: bool) -> dict:
    """Favorite (``what="favorite"``) or watched (``"played"``); returns the item's new user data."""
    signed = client.account(kind)
    if signed is None:
        raise SignInRequired()
    if kind == JELLYFIN:
        path = f"/{'UserFavoriteItems' if what == 'favorite' else 'UserPlayedItems'}/{quote(item_id, safe='')}"
        params = {"userId": signed.user_id}
    else:
        path = f"/Users/{signed.user_id}/{'FavoriteItems' if what == 'favorite' else 'PlayedItems'}/{quote(item_id, safe='')}"
        params = None
    data = client.request(kind, "POST" if on else "DELETE", path, params=params)
    client.drop(kind, ("item", item_id))
    return data if isinstance(data, dict) else {}


def set_favorite(key: str, on: bool) -> dict:
    kind, ident = parse_key(key)
    return _mark(kind, ident, "favorite", on)


def set_played(key: str, on: bool) -> dict:
    kind, ident = parse_key(key)
    return _mark(kind, ident, "played", on)


def hide_from_resume(key: str) -> None:
    """Out of "Continue watching": Emby hides it; Jellyfin forgets the position (as its web client does)."""
    kind, ident = parse_key(key)
    signed = client.account(kind)
    if signed is None:
        raise SignInRequired()
    item_id = quote(ident, safe="")
    if kind == JELLYFIN:
        try:
            client.request(kind, "POST", f"/UserItems/{item_id}/UserData", params={"userId": signed.user_id},
                           body={"PlaybackPositionTicks": 0})
        except MediaServerError:  # before 10.9: the user's own route
            client.request(kind, "POST", f"/Users/{signed.user_id}/Items/{item_id}/UserData",
                           body={"PlaybackPositionTicks": 0})
    else:
        client.request(kind, "POST", f"/Users/{signed.user_id}/Items/{item_id}/HideFromResume",
                       params={"Hide": "true"})
    client.drop(kind, ("item", ident))
