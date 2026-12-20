"""Items as the server lists them (a ``BaseItemDto``), and the shapes the shared pages show.

Only what the pages read is kept. Every field is checked for its type: a server of either kind,
of any version, may leave one out or send another shape.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ...i18n import tr
from ..search.models import SearchVideo
from . import key

TICKS = 10_000_000  # 100-ns ticks per second

# What plays (a file); everything else opens as a list of what it holds.
PLAYABLE = frozenset({"Movie", "Episode", "Video", "MusicVideo", "Audio", "AudioBook", "Trailer", "TvChannel"})
# Containers whose pictures are posters (2:3) or squares: a 16:9 card prefers their thumb or backdrop.
_POSTER_TYPES = frozenset({"Movie", "Series", "Season", "BoxSet", "Person", "MusicAlbum", "MusicArtist", "Audio",
                           "Playlist", "AudioBook", "Book", "Trailer"})
# Item types the browse pages list and search finds.
VIDEO_TYPES = ("Movie", "Episode", "Video", "MusicVideo")
CONTAINER_TYPES = ("Series", "BoxSet", "MusicAlbum", "Playlist", "Folder", "CollectionFolder")
SEARCH_TYPES = ("Movie", "Series", "Episode", "Video", "MusicVideo", "BoxSet", "MusicAlbum", "Audio", "Playlist")


def _text(value: Any, limit: int = 500) -> str:
    return str(value).strip()[:limit] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _int(value: Any) -> int:
    try:
        return int(value) if value is not None and not isinstance(value, bool) else 0
    except (TypeError, ValueError):
        return 0


def _float(value: Any) -> float:
    try:
        return float(value) if value is not None and not isinstance(value, bool) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _names(value: Any, limit: int = 60) -> tuple[str, ...]:
    """A list of strings, or of ``{"Name": …}`` objects."""
    found = []
    for item in value if isinstance(value, list) else ():
        name = _text(item.get("Name") if isinstance(item, dict) else item, 200)
        if name and name not in found:
            found.append(name)
    return tuple(found[:limit])


def _named_ids(value: Any, limit: int = 60) -> tuple[tuple[str, str], ...]:
    """``(id, name)`` of ``[{"Id", "Name"}]`` entries (studios, genres, artists)."""
    found = []
    for item in value if isinstance(value, list) else ():
        if isinstance(item, dict):
            ident, name = _text(item.get("Id"), 64), _text(item.get("Name"), 200)
            if name:
                found.append((ident, name))
    return tuple(found[:limit])


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    role: str = ""
    type: str = ""  # Actor, Director, Writer, Producer, GuestStar, Composer…
    image_tag: str = ""


@dataclass(frozen=True)
class Stream:
    type: str  # Video, Audio, Subtitle
    codec: str = ""
    title: str = ""
    language: str = ""
    width: int = 0
    height: int = 0
    channels: int = 0
    bitrate: int = 0
    default: bool = False
    external: bool = False
    index: int = -1  # the stream's number in its file (what the subtitle route asks for)
    text: bool = False  # a text subtitle the server can hand over as SRT (not a picture format)


@dataclass(frozen=True)
class Chapter:
    start_ms: int
    name: str = ""
    marker: str = ""  # Emby's IntroStart / IntroEnd / CreditsStart (its own intro detection)


@dataclass(frozen=True)
class Source:
    """One version of a playable item (a file, a ``.strm`` address…)."""
    id: str
    name: str = ""
    container: str = ""
    path: str = ""
    size: int = 0
    bitrate: int = 0
    protocol: str = ""
    remote: bool = False
    streams: tuple[Stream, ...] = ()


@dataclass(frozen=True)
class UserData:
    played: bool = False
    favorite: bool = False
    play_count: int = 0
    position_ticks: int = 0
    played_percentage: float = 0.0
    unplayed: int = 0
    last_played: str = ""


@dataclass(frozen=True)
class Item:
    kind: str  # the server kind
    id: str
    name: str
    type: str = ""
    is_folder: bool = False
    collection_type: str = ""
    media_type: str = ""
    parent_id: str = ""
    overview: str = ""
    original_title: str = ""
    sort_name: str = ""
    taglines: tuple[str, ...] = ()
    year: int = 0
    premiere_date: str = ""
    end_date: str = ""
    date_created: str = ""
    runtime_ticks: int = 0
    official_rating: str = ""
    community_rating: float = 0.0
    critic_rating: float = 0.0
    genres: tuple[tuple[str, str], ...] = ()  # (id, name); the id may be "" (older servers)
    tags: tuple[str, ...] = ()
    studios: tuple[tuple[str, str], ...] = ()
    people: tuple[Person, ...] = ()
    artists: tuple[tuple[str, str], ...] = ()
    album: str = ""
    album_id: str = ""
    album_artist: str = ""
    series_id: str = ""
    series_name: str = ""
    season_id: str = ""
    season_name: str = ""
    index: int = 0
    parent_index: int = 0
    child_count: int = 0
    recursive_count: int = 0
    width: int = 0
    height: int = 0
    path: str = ""
    container: str = ""
    status: str = ""  # a series' Continuing / Ended
    image_tags: dict[str, str] = field(default_factory=dict)
    backdrop_tags: tuple[str, ...] = ()
    # Pictures borrowed from a parent (an episode's series, an album's cover)
    parent_thumb: tuple[str, str] = ("", "")
    parent_backdrop: tuple[str, str] = ("", "")
    parent_primary: tuple[str, str] = ("", "")
    provider_ids: dict[str, str] = field(default_factory=dict)
    external_urls: tuple[tuple[str, str], ...] = ()
    user: UserData = field(default_factory=UserData)
    sources: tuple[Source, ...] = ()
    chapters: tuple[Chapter, ...] = ()
    can_download: bool = True  # the server says False when the account may stream but not download

    # ── identity ─────────────────────────────────────────────────────────────
    @property
    def key(self) -> str:
        return key(self.kind, self.id)

    @property
    def playable(self) -> bool:
        return self.type in PLAYABLE and not self.is_folder

    @property
    def is_container(self) -> bool:
        return not self.playable

    @property
    def is_audio(self) -> bool:
        return self.type in ("Audio", "AudioBook") or self.media_type == "Audio"

    @property
    def duration(self) -> float:
        return self.runtime_ticks / TICKS if self.runtime_ticks > 0 else 0.0

    @property
    def date(self) -> str:
        return (self.premiere_date or self.date_created)[:10]

    @property
    def episode_code(self) -> str:
        """``S01E02`` for an episode (``E02`` without a season number)."""
        if self.type != "Episode" or not self.index:
            return ""
        return (f"S{self.parent_index:02d}" if self.parent_index else "") + f"E{self.index:02d}"

    @property
    def owner(self) -> str:
        """The author line: the series, the album artist, the first studio or artist."""
        if self.type in ("Episode", "Season") and self.series_name:
            return self.series_name
        if self.album_artist:
            return self.album_artist
        if self.artists:
            return self.artists[0][1]
        if self.studios:
            return self.studios[0][1]
        return ""

    # ── pictures ────────────────────────────────────────────────────────────
    def picture(self, *, wide: bool = True, width: int = 480) -> str:
        """The best picture for a 16:9 card (``wide``) or the item's own primary picture."""
        from .client import image_url

        primary = self.image_tags.get("Primary", "")
        thumb = self.image_tags.get("Thumb", "")
        backdrop = self.backdrop_tags[0] if self.backdrop_tags else ""
        own = [("Primary", self.id, primary)]
        if wide and self.type in _POSTER_TYPES:
            own = [("Thumb", self.id, thumb), ("Backdrop", self.id, backdrop), *own]
        elif wide:
            own += [("Thumb", self.id, thumb), ("Backdrop", self.id, backdrop)]
        borrowed = [("Thumb", *self.parent_thumb), ("Backdrop", *self.parent_backdrop), ("Primary", *self.parent_primary)]
        for kind, ident, tag in [*own, *borrowed]:
            if ident and tag:
                return image_url(self.kind, ident, kind, tag, width=width, index=0 if kind == "Backdrop" else None)
        return ""

    def poster(self, width: int = 360) -> str:
        return self.picture(wide=False, width=width)

    def backdrop(self, width: int = 1280) -> str:
        from .client import image_url

        if self.backdrop_tags:
            return image_url(self.kind, self.id, "Backdrop", self.backdrop_tags[0], width=width, index=0)
        ident, tag = self.parent_backdrop
        return image_url(self.kind, ident, "Backdrop", tag, width=width, index=0) if ident and tag else ""

    def origin(self) -> tuple[str, str]:
        """``(site, key)`` of the post this file was downloaded from, as IwaraTool's NFO names it
        (``<uniqueid type="iwara">``); ``("", "")`` for anything else. Iwara IDs are case-insensitive,
        and the servers keep them in lower case."""
        ids = {name.lower(): value.strip() for name, value in self.provider_ids.items()}
        iwara = ids.get("iwara", "")
        if re.fullmatch(r"[A-Za-z0-9]{6,32}", iwara):
            return "iwara", iwara.lower()
        hanime = ids.get("hanime1", "")
        if re.fullmatch(r"[0-9]{1,12}", hanime):
            return "hanime1", f"hanime1-{hanime}"
        return "", ""

    def file_name(self) -> str:
        """The file's own name on the server (``Clip.mkv``), else the item's name with its container."""
        path = (self.sources[0].path if self.sources and self.sources[0].path else self.path).replace("\\", "/")
        name = path.rsplit("/", 1)[-1] if "/" in path else path
        if name and "." in name and not name.lower().endswith(".strm"):
            return name
        container = (self.sources[0].container if self.sources else self.container).split(",")[0].strip().lower()
        return f"{self.name or self.id}.{container or ('mp3' if self.is_audio else 'mp4')}"

    def folder_name(self) -> str:
        """Where it sits: the series (and season), the album, or the folder on the server's disk."""
        if self.series_name:
            return self.series_name + (f"/{self.season_name}" if self.season_name else "")
        if self.album:
            return (f"{self.album_artist}/" if self.album_artist else "") + self.album
        path = (self.sources[0].path if self.sources and self.sources[0].path else self.path).replace("\\", "/")
        parts = [part for part in path.split("/") if part]
        return parts[-2] if len(parts) >= 2 else ""

    def metadata(self) -> dict:
        """Stable fields for download rules, history and the library (the Iwara-shaped record)."""
        from . import label, watch_url

        owner = self.owner or label(self.kind)
        return {
            "id": self.key, "title": self.name or self.id, "source_url": watch_url(self.key), "provider": self.kind,
            "body": self.overview, "createdAt": self.premiere_date or self.date_created, "rating": self.official_rating,
            "user": {"username": owner, "name": owner}, "numViews": 0, "numLikes": 0,
            "tags": [name for _id, name in self.genres] + list(self.tags),
            "file": {"duration": int(self.duration)},
        }

    # ── the card shape ───────────────────────────────────────────────────────
    def search_video(self) -> SearchVideo:
        title = self.name or self.id
        if self.episode_code:
            title = f"{self.episode_code} · {title}"
        info = {
            "type": self.type, "folder": self.is_container, "count": self.child_count or self.recursive_count,
            "year": self.year, "rating": self.community_rating, "official": self.official_rating,
            "played": self.user.played, "favorite": self.user.favorite, "unplayed": self.user.unplayed,
            "progress": self.user.played_percentage, "collection": self.collection_type,
        }
        if self.playable:  # where a download lands (the waiting list shows it before queueing)
            info.update(file=self.file_name(), folder=self.folder_name())
        return SearchVideo(
            video_id=self.key,
            title=title,
            author_name=self.owner,
            published_at=self.premiere_date or self.date_created,
            duration=self.duration if self.playable else 0.0,
            tags=tuple(name for _id, name in self.genres) + self.tags,
            thumbnail_url=self.picture(),
            source_kind=self.kind,
            downloadable=self.playable,
            raw={"mediaserver": info},
            width=self.width,
            height=self.height,
            likes_known=False,
        )


def _user_data(data: Any) -> UserData:
    if not isinstance(data, dict):
        return UserData()
    return UserData(
        played=bool(data.get("Played")), favorite=bool(data.get("IsFavorite")), play_count=_int(data.get("PlayCount")),
        position_ticks=_int(data.get("PlaybackPositionTicks")), played_percentage=_float(data.get("PlayedPercentage")),
        unplayed=_int(data.get("UnplayedItemCount")), last_played=_text(data.get("LastPlayedDate"), 40),
    )


def _streams(value: Any) -> tuple[Stream, ...]:
    found = []
    for item in value if isinstance(value, list) else ():
        if not isinstance(item, dict) or _text(item.get("Type"), 20) not in ("Video", "Audio", "Subtitle"):
            continue
        found.append(Stream(
            type=_text(item.get("Type"), 20), codec=_text(item.get("Codec"), 40),
            title=_text(item.get("DisplayTitle") or item.get("Title"), 200), language=_text(item.get("Language"), 20),
            width=_int(item.get("Width")), height=_int(item.get("Height")), channels=_int(item.get("Channels")),
            bitrate=_int(item.get("BitRate")), default=bool(item.get("IsDefault")),
            external=bool(item.get("IsExternal")), index=_int(item.get("Index")) if "Index" in item else -1,
            text=bool(item.get("IsTextSubtitleStream")) or _text(item.get("Codec"), 40).lower() in _TEXT_SUBTITLES,
        ))
    return tuple(found[:40])


def _sources(value: Any) -> tuple[Source, ...]:
    found = []
    for item in value if isinstance(value, list) else ():
        if isinstance(item, dict):
            found.append(Source(
                id=_text(item.get("Id"), 64), name=_text(item.get("Name"), 300), container=_text(item.get("Container"), 40),
                path=_text(item.get("Path"), 1000), size=_int(item.get("Size")), bitrate=_int(item.get("Bitrate")),
                protocol=_text(item.get("Protocol"), 20), remote=bool(item.get("IsRemote")),
                streams=_streams(item.get("MediaStreams")),
            ))
    return tuple(found[:10])


_TEXT_SUBTITLES = frozenset({"srt", "subrip", "ass", "ssa", "vtt", "webvtt", "mov_text", "text", "smi", "sami"})


def _chapters(value: Any) -> tuple[Chapter, ...]:
    if not isinstance(value, list):
        return ()
    found = []
    for entry in value[:400]:
        if isinstance(entry, dict):
            found.append(Chapter(max(0, _int(entry.get("StartPositionTicks")) // 10_000), _text(entry.get("Name"), 200),
                                 _text(entry.get("MarkerType"), 40)))
    return tuple(sorted(found, key=lambda chapter: chapter.start_ms))


def _people(value: Any) -> tuple[Person, ...]:
    found = []
    for item in value if isinstance(value, list) else ():
        if isinstance(item, dict) and _text(item.get("Name"), 200):
            found.append(Person(_text(item.get("Id"), 64), _text(item.get("Name"), 200), _text(item.get("Role"), 200),
                                _text(item.get("Type"), 40), _text(item.get("PrimaryImageTag"), 64)))
    return tuple(found[:80])


def _tag_pair(data: dict, item_key: str, tag_key: str, *, first: bool = False) -> tuple[str, str]:
    tag = data.get(tag_key)
    if first:
        tag = tag[0] if isinstance(tag, list) and tag else ""
    return (_text(data.get(item_key), 64), _text(tag, 64)) if data.get(item_key) and tag else ("", "")


def parse_item(kind: str, data: Any) -> Item | None:
    """An item from the API, ``None`` for anything without an id."""
    if not isinstance(data, dict):
        return None
    ident = _text(data.get("Id"), 64)
    if not key(kind, ident):
        return None
    images = data.get("ImageTags")
    image_tags = {str(k): _text(v, 64) for k, v in images.items() if isinstance(v, str)} if isinstance(images, dict) else {}
    providers = data.get("ProviderIds")
    provider_ids = {str(k): _text(v, 100) for k, v in providers.items() if _text(v, 100)} if isinstance(providers, dict) else {}
    urls = []
    for item in data.get("ExternalUrls") if isinstance(data.get("ExternalUrls"), list) else ():
        if isinstance(item, dict) and str(item.get("Url") or "").startswith("https://"):
            urls.append((_text(item.get("Name"), 60), _text(item.get("Url"), 500)))
    tags = _names(data.get("Tags")) or _names(data.get("TagItems"))
    genres = _named_ids(data.get("GenreItems")) or tuple(("", name) for name in _names(data.get("Genres")))
    streams_parent = data.get("MediaStreams")
    sources = _sources(data.get("MediaSources"))
    if not sources and isinstance(streams_parent, list):
        sources = (Source(id=ident, container=_text(data.get("Container"), 40), path=_text(data.get("Path"), 1000),
                          size=_int(data.get("Size")), bitrate=_int(data.get("Bitrate")), streams=_streams(streams_parent)),)
    chapters = data.get("Chapters")
    return Item(
        kind=kind, id=ident, name=_text(data.get("Name"), 500), type=_text(data.get("Type"), 40),
        is_folder=bool(data.get("IsFolder")), collection_type=_text(data.get("CollectionType"), 40),
        media_type=_text(data.get("MediaType"), 20), parent_id=_text(data.get("ParentId"), 64),
        overview=_text(data.get("Overview"), 20000), original_title=_text(data.get("OriginalTitle"), 500),
        sort_name=_text(data.get("SortName"), 500), taglines=_names(data.get("Taglines"), 5),
        year=_int(data.get("ProductionYear")), premiere_date=_text(data.get("PremiereDate"), 40),
        end_date=_text(data.get("EndDate"), 40), date_created=_text(data.get("DateCreated"), 40),
        runtime_ticks=_int(data.get("RunTimeTicks")), official_rating=_text(data.get("OfficialRating"), 40),
        community_rating=_float(data.get("CommunityRating")), critic_rating=_float(data.get("CriticRating")),
        genres=genres, tags=tags, studios=_named_ids(data.get("Studios")), people=_people(data.get("People")),
        artists=_named_ids(data.get("ArtistItems")), album=_text(data.get("Album"), 500),
        album_id=_text(data.get("AlbumId"), 64), album_artist=_text(data.get("AlbumArtist"), 300),
        series_id=_text(data.get("SeriesId"), 64), series_name=_text(data.get("SeriesName"), 500),
        season_id=_text(data.get("SeasonId"), 64), season_name=_text(data.get("SeasonName"), 300),
        index=_int(data.get("IndexNumber")), parent_index=_int(data.get("ParentIndexNumber")),
        child_count=_int(data.get("ChildCount")), recursive_count=_int(data.get("RecursiveItemCount")),
        width=_int(data.get("Width")), height=_int(data.get("Height")), path=_text(data.get("Path"), 1000),
        container=_text(data.get("Container"), 40), status=_text(data.get("Status"), 40),
        image_tags=image_tags, backdrop_tags=_names(data.get("BackdropImageTags"), 5),
        parent_thumb=_tag_pair(data, "ParentThumbItemId", "ParentThumbImageTag"),
        parent_backdrop=_tag_pair(data, "ParentBackdropItemId", "ParentBackdropImageTags", first=True),
        parent_primary=next((pair for pair in (_tag_pair(data, "SeriesId", "SeriesPrimaryImageTag"),
                                               _tag_pair(data, "AlbumId", "AlbumPrimaryImageTag")) if pair[0]), ("", "")),
        provider_ids=provider_ids, external_urls=tuple(urls[:12]), user=_user_data(data.get("UserData")),
        sources=sources, chapters=_chapters(chapters),
        can_download=data.get("CanDownload") is not False,  # only an explicit "no" forbids it
    )


@dataclass(frozen=True)
class ItemsPage:
    items: tuple[Item, ...] = ()
    total: int = 0
    start: int = 0

    @property
    def has_more(self) -> bool:
        return self.start + len(self.items) < self.total


def parse_page(kind: str, data: Any, start: int = 0) -> ItemsPage:
    """``{"Items": […], "TotalRecordCount": n}``, or a bare list (``/Items/Latest``)."""
    raw = data.get("Items") if isinstance(data, dict) else data
    items = tuple(item for item in (parse_item(kind, entry) for entry in (raw if isinstance(raw, list) else ())) if item)
    total = _int(data.get("TotalRecordCount")) if isinstance(data, dict) else 0
    return ItemsPage(items, max(total, start + len(items)), start)


def type_label(item_type: str, collection_type: str = "") -> str:
    """A short name for the kind of item."""
    if item_type == "CollectionFolder":
        return collection_label(collection_type)
    return {
        "Movie": tr("Movie", "电影", "映画"),
        "Series": tr("Series", "剧集", "シリーズ"),
        "Season": tr("Season", "季", "シーズン"),
        "Episode": tr("Episode", "单集", "エピソード"),
        "Video": tr("Video", "视频", "動画"),
        "MusicVideo": tr("Music video", "音乐视频", "ミュージックビデオ"),
        "Audio": tr("Track", "音轨", "トラック"),
        "AudioBook": tr("Audiobook", "有声书", "オーディオブック"),
        "MusicAlbum": tr("Album", "专辑", "アルバム"),
        "MusicArtist": tr("Artist", "艺术家", "アーティスト"),
        "BoxSet": tr("Collection", "合集", "コレクション"),
        "Playlist": tr("Playlist", "播放列表", "プレイリスト"),
        "Folder": tr("Folder", "文件夹", "フォルダー"),
        "Person": tr("Person", "人物", "人物"),
        "Genre": tr("Genre", "类型", "ジャンル"),
        "MusicGenre": tr("Genre", "类型", "ジャンル"),
        "Studio": tr("Studio", "工作室", "スタジオ"),
        "Trailer": tr("Trailer", "预告片", "予告編"),
        "Book": tr("Book", "书籍", "本"),
        "Photo": tr("Photo", "照片", "写真"),
        "PhotoAlbum": tr("Photo album", "相册", "アルバム"),
    }.get(item_type, item_type or tr("Item", "条目", "項目"))


def collection_label(collection_type: str) -> str:
    return {
        "movies": tr("Movies", "电影", "映画"),
        "tvshows": tr("Shows", "剧集", "番組"),
        "music": tr("Music", "音乐", "音楽"),
        "musicvideos": tr("Music videos", "音乐视频", "ミュージックビデオ"),
        "homevideos": tr("Home videos", "家庭视频", "ホームビデオ"),
        "boxsets": tr("Collections", "合集", "コレクション"),
        "playlists": tr("Playlists", "播放列表", "プレイリスト"),
        "books": tr("Books", "书籍", "本"),
        "photos": tr("Photos", "照片", "写真"),
        "livetv": tr("Live TV", "电视直播", "ライブ TV"),
        "mixed": tr("Mixed", "混合内容", "混在"),
        "": tr("Library", "媒体库", "ライブラリ"),
    }.get(collection_type, collection_type)
