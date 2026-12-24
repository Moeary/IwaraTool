"""Portable output-path construction for downloaded media."""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime

from ...config import DEFAULT_FILENAME_TEMPLATE, app_config
from ...i18n import tr
from .. import hanime1
from .task_metadata import extract_date_text


WINDOWS_SAFE_PATH_LIMIT = 240
WINDOWS_MIN_PATH_SEGMENT_LENGTH = 32
WINDOWS_RESERVED_FILENAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }
)
FILENAME_TEMPLATE_TOKENS = frozenset(
    {
        "YYYY-MM-DD",
        "YYYY",
        "MM",
        "DD",
        "date",
        "title",
        "id",
        "username",
        "author",
        "quality",
        "views",
        "likes",
        "comments",
        "duration",
        "slug",
        "rating",
    }
)
_TEMPLATE_TOKEN_RE = re.compile(r"\{([^{}]+)\}")


def validate_filename_template(template: str) -> tuple[bool, str]:
    """Validate a portable relative output template before it is saved."""

    raw = str(template or "").strip().replace("\\", "/")
    if not raw:
        return False, tr("The template is empty.", "命名规则是空的。", "テンプレートが空です。")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return False, tr("It must be a path inside the download folder, without a drive or a leading slash.",
                         "只能写下载目录内的相对路径，开头不能有盘符或斜杠。",
                         "ダウンロードフォルダー内の相対パスにしてください（ドライブ名や先頭のスラッシュは不可）。")
    if any(segment.strip() in {".", ".."} for segment in raw.split("/")):
        return False, tr("A folder cannot be named . or ..", "文件夹名不能是 . 或 ..", "フォルダー名に . や .. は使えません。")

    tokens = _TEMPLATE_TOKEN_RE.findall(raw)
    unknown = sorted({token for token in tokens if token not in FILENAME_TEMPLATE_TOKENS})
    if unknown:
        name = f"{{{unknown[0]}}}"
        return False, tr(f"Unknown placeholder: {name}", f"没有这个占位符：{name}", f"不明なプレースホルダー: {name}")
    without_tokens = _TEMPLATE_TOKEN_RE.sub("", raw)
    if "{" in without_tokens or "}" in without_tokens:
        return False, tr("A brace has no partner.", "花括号没有成对。", "波かっこの対応が取れていません。")
    if any(char in without_tokens for char in '\x00\r\n<>:"|?*'):
        return False, tr('Files cannot have these characters in their names: < > : " | ? *',
                         '文件名里不能有这些字符：< > : " | ? *', 'ファイル名に使えない文字があります: < > : " | ? *')
    if not raw.rstrip("/").split("/")[-1].strip():
        return False, tr("The file name is missing.", "缺少文件名。", "ファイル名がありません。")
    return True, ""


SITE_FOLDER_DEFAULTS = {"iwara": "Iwara", "hanime1": "Hanime1", "jellyfin": "Jellyfin", "emby": "Emby"}


def clean_site_folder(text: str) -> str:
    """A site folder as typed: a relative path, each part made safe; ``""`` when nothing usable is left."""
    parts = [part.strip() for part in str(text or "").replace("\\", "/").split("/")]
    parts = [DownloadPathMixin._sanitize_path_segment(part) for part in parts if part and part not in (".", "..")]
    return "/".join(part for part in parts if part)


def site_folder_name(site: str) -> str:
    """The folder a site's files go into below the download folder (Settings → the site's page)."""
    default = SITE_FOLDER_DEFAULTS.get(site, "")
    value = clean_site_folder(str(getattr(app_config, f"site_folder_{site}", "") or "")) if default else ""
    return value or default


def site_folder(video_id: str) -> str:
    """The folder a site's downloads go into under the download folder (Settings → Downloads), ``""`` when
    that is off. Only sources that follow the rule's file name template: ASMR.one works and media server
    files have their own folders (``ASMR/…``, ``Jellyfin/…``)."""
    if not app_config.download_site_folders:
        return ""
    from ..media_sources import source_for

    source = source_for(video_id)
    if source is None:
        return site_folder_name("iwara")
    return site_folder_name(hanime1.SOURCE) if source.key == hanime1.SOURCE else ""


def site_folders() -> tuple[str, ...]:
    """Every folder ``site_folder`` may add."""
    return tuple(dict.fromkeys((site_folder_name("iwara"), site_folder_name(hanime1.SOURCE),
                                "Iwara", "Hanime1")))


class DownloadPathMixin:
    """Build and sanitize download paths without coupling them to scheduling."""

    def _build_output_relative_path(
        self,
        *,
        title: str,
        video_id: str,
        author: str,
        published_at: str,
        quality: str,
        likes: int,
        views: int,
        comments: int,
        duration: int,
        slug: str,
        rating: str,
        filename_template: str | None = None,
        username: str = "",
    ) -> str:
        raw_template = (
            app_config.filename_template if filename_template is None else filename_template
        ) or ""
        raw_template = raw_template.strip() or DEFAULT_FILENAME_TEMPLATE
        template = raw_template.replace("\\", "/")

        date_text = extract_date_text(published_at) or datetime.now().strftime("%Y-%m-%d")
        year, month, day = date_text.split("-")
        author_value = (author or username or "unknown").strip() or "unknown"
        username_value = (username or author_value or "unknown").strip() or "unknown"

        def safe(value) -> str:
            return str(value).replace("/", "-").replace("\\", "-")

        mapping = {
            "{YYYY-MM-DD}": safe(date_text),
            "{YYYY}": safe(year),
            "{MM}": safe(month),
            "{DD}": safe(day),
            "{date}": safe(date_text),
            "{title}": safe(title),
            "{id}": safe(video_id),
            "{username}": safe(username_value),
            "{author}": safe(author_value),
            "{quality}": safe(quality or "unknown"),
            "{likes}": safe(str(likes)),
            "{views}": safe(str(views)),
            "{comments}": safe(str(comments)),
            "{duration}": safe(str(duration)),
            "{slug}": safe(slug),
            "{rating}": safe(rating),
        }
        for token, value in mapping.items():
            template = template.replace(token, value)

        parts = [part for part in template.split("/") if part.strip()]
        if not parts:
            parts = [f"{date_text}_{title}_{video_id}.mp4"]

        folder = [part for part in site_folder(video_id).split("/") if part]
        if folder and [part.casefold() for part in parts[:len(folder)]] != [part.casefold() for part in folder]:
            parts[:0] = folder
        parts = [self._sanitize_path_segment(part) for part in parts]
        if not parts[-1].lower().endswith(".mp4"):
            parts[-1] += ".mp4"
        if hanime1.native_id(video_id):
            parts[-1] = hanime1.keyed_stem(parts[-1][:-4], video_id) + ".mp4"
        parts = self._fit_output_path_to_windows_limit(parts)
        if hanime1.native_id(video_id) and hanime1.filename_key(parts[-1][:-4]) != video_id:
            # The Windows path limit can cut through a key in the middle of a long template.
            budget = self._windows_path_length(parts[-1]) - 4
            parts[-1] = hanime1.keyed_stem(safe(title or video_id), video_id, max_units=budget) + ".mp4"
            parts[-1] = self._sanitize_path_segment(parts[-1])
        return os.path.join(*parts)

    @classmethod
    def _sanitize_path_segment(cls, name: str) -> str:
        """Return a portable, Windows-safe single path segment."""
        cleaned = re.sub(r'[\x00-\x1f\\/:*?"<>|\x7f]', "-", str(name)).strip(" .")
        if cleaned in ("", ".", ".."):
            return "_"
        stem = cleaned.split(".", 1)[0].rstrip(" ").upper()
        if stem in WINDOWS_RESERVED_FILENAMES:
            cleaned = f"_{cleaned}"
        return cls._shorten_path_segment(cleaned, WINDOWS_SAFE_PATH_LIMIT)

    @staticmethod
    def _windows_path_length(path: str) -> int:
        """Count UTF-16 code units, the length Windows uses for paths."""
        return len(path.encode("utf-16-le")) // 2

    @classmethod
    def _shorten_path_segment(cls, name: str, max_length: int) -> str:
        """Shorten a segment while retaining both its beginning and ending."""
        if cls._windows_path_length(name) <= max_length:
            return name

        stem, extension = os.path.splitext(name)
        if cls._windows_path_length(extension) > max_length - 14:
            stem, extension = name, ""
        digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
        marker = f"-{digest}-"
        available = max(
            1,
            max_length
            - cls._windows_path_length(extension)
            - cls._windows_path_length(marker),
        )
        prefix_length = max(1, available * 2 // 5)
        suffix_length = max(1, available - prefix_length)
        prefix = cls._trim_to_windows_length(stem, prefix_length)
        suffix = cls._trim_to_windows_length(stem, suffix_length, from_end=True)
        return f"{prefix}{marker}{suffix}{extension}"

    @classmethod
    def _fit_output_path_to_windows_limit(cls, parts: list[str]) -> list[str]:
        """Keep output paths usable by Windows and its temporary download files."""
        result = list(parts)
        base_dir = os.path.abspath(app_config.download_dir)
        while cls._windows_path_length(os.path.join(base_dir, *result)) > WINDOWS_SAFE_PATH_LIMIT:
            candidates = [
                (cls._windows_path_length(part), index)
                for index, part in enumerate(result)
                if cls._windows_path_length(part) > WINDOWS_MIN_PATH_SEGMENT_LENGTH
            ]
            if not candidates:
                break
            _, index = max(candidates)
            current_length = cls._windows_path_length(result[index])
            excess = (
                cls._windows_path_length(os.path.join(base_dir, *result))
                - WINDOWS_SAFE_PATH_LIMIT
            )
            target_length = max(
                WINDOWS_MIN_PATH_SEGMENT_LENGTH,
                current_length - excess,
            )
            result[index] = cls._shorten_path_segment(result[index], target_length)
        return result

    @classmethod
    def _trim_to_windows_length(
        cls,
        text: str,
        max_length: int,
        *,
        from_end: bool = False,
    ) -> str:
        chars = reversed(text) if from_end else iter(text)
        kept: list[str] = []
        length = 0
        for char in chars:
            char_length = cls._windows_path_length(char)
            if length + char_length > max_length:
                break
            kept.append(char)
            length += char_length
        if from_end:
            kept.reverse()
        return "".join(kept)
