"""How many pixels a picture has, read from the beginning of its file."""
from __future__ import annotations

from struct import error, unpack_from

EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif", "bmp")
SYSTEM_EXTENSIONS = ("heic", "heif", "avif")  # photos of some phones: shown where the system can decode them
SYSTEM_KINDS = ("heic", "avif")
_FIRST = 64 * 1024  # HEIC and AVIF name their sizes this early


def image_kind(data: bytes) -> str:
    """``jpg`` / ``png`` / ``gif`` / ``webp`` / ``bmp`` / ``heic`` / ``avif``, whatever the file is called;
    ``""`` for anything else."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[4:8] == b"ftyp":
        brands = data[8:max(16, min(256, int.from_bytes(data[:4], "big")))]
        if b"avif" in brands or b"avis" in brands:
            return "avif"
        return "heic" if any(brand in brands for brand in (b"heic", b"heix", b"heim", b"heis", b"mif1")) else ""
    return "bmp" if data[:2] == b"BM" else ""


def image_size(data: bytes) -> tuple[int, int]:
    """``(width, height)``; ``(0, 0)`` when this is no such picture, or ends before it says."""
    read = _READERS.get(image_kind(data))
    if read is None:
        return 0, 0
    try:
        width, height = read(data)
    except error:
        return 0, 0
    return (width, height) if width > 0 and height > 0 else (0, 0)


def _jpeg(data: bytes) -> tuple[int, int]:
    at = 2
    while at + 1 < len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:  # padding before a marker
            at += 1
        elif marker == 0x01 or 0xD0 <= marker <= 0xD8:  # no length after it
            at += 2
        elif marker in (0xD9, 0xDA):  # the picture itself: a frame header comes before it
            break
        elif 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = unpack_from(">HH", data, at + 5)
            return width, height
        else:
            at += 2 + unpack_from(">H", data, at + 2)[0]
    return 0, 0


def _webp(data: bytes) -> tuple[int, int]:
    chunk = data[12:16]
    if chunk == b"VP8 ":
        width, height = unpack_from("<HH", data, 26)
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L":
        bits = unpack_from("<I", data, 21)[0]
        return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
    if chunk == b"VP8X" and len(data) >= 30:
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return 0, 0


def _bmp(data: bytes) -> tuple[int, int]:
    if unpack_from("<I", data, 14)[0] == 12:  # OS/2's short header
        return unpack_from("<HH", data, 18)
    width, height = unpack_from("<ii", data, 18)
    return width, abs(height)  # a height below 0: the rows run from the top


def _boxes(data: bytes) -> tuple[int, int]:
    """The largest size named: a photo's tiles and its thumbnail have theirs too."""
    sizes, at = [(0, 0)], data.find(b"ispe", 0, _FIRST)
    while at >= 0:
        sizes.append(unpack_from(">II", data, at + 8))
        at = data.find(b"ispe", at + 4, _FIRST)
    return max(sizes, key=lambda size: size[0] * size[1])


_READERS = {"jpg": _jpeg, "webp": _webp, "bmp": _bmp, "heic": _boxes, "avif": _boxes,
            "png": lambda data: unpack_from(">II", data, 16),
            "gif": lambda data: unpack_from("<HH", data, 6)}
