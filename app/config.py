"""Application configuration in ``config.ini`` (read and written by ``app.settings_store``)."""
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from .paths import app_data_dir, app_root_dir, default_download_dir
from .settings_store import open_settings


DEFAULT_FILENAME_TEMPLATE = "{author}/{YYYY-MM-DD}_{title}_{id}.mp4"
# Prefilled local proxy address: Clash Verge Rev's mixed port.  Both proxies
# start disabled, so requests follow the system proxy / TUN until the user
# turns one on, and any other port (such as older CFW's 7890) can be entered.
DEFAULT_PROXY_URL = "http://127.0.0.1:7897"
LEGACY_FILENAME_TEMPLATE = "{username}/{YYYYMMDD}_{title}_{id}.mp4"
LEGACY_FILENAME_TEMPLATES = frozenset(
    {
        LEGACY_FILENAME_TEMPLATE,
        "{username}/{YYYY-MM-DD}_{title}_{id}.mp4",
    }
)


def _app_root_dir() -> str:
    """Directory where the app is launched (portable-friendly)."""
    return str(app_root_dir())


def _app_data_dir() -> str:
    data_dir = app_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    return str(data_dir)


class _Setting:
    """Plain persisted setting: the attribute name is the settings key."""

    def __set_name__(self, owner, name):
        self._key = name

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        return obj._get(self._key)

    def __set__(self, obj, value):
        if isinstance(AppConfig._DEFAULTS.get(self._key), bool):
            value = bool(value)
        obj._set(self._key, value)


class AppConfig:
    """Persistent application settings wrapper."""

    _DEFAULTS = {
        "download_dir": str(default_download_dir()),
        "max_concurrent": 3,
        "task_stall_timeout_seconds": 30,
        "auto_restore_stalled_cancelled": False,
        # Failed tasks whose error looks transient are re-queued once the queue is idle.
        "auto_retry_failed_enabled": False,
        "auto_retry_failed_max_attempts": 3,
        "auto_retry_failed_immediately": False,  # do not wait for the queue to empty
        "auto_retry_failed_retry_keywords": "",  # always retry errors containing these
        "auto_retry_failed_skip_keywords": "",  # never retry errors containing these
        "api_proxy_enabled": False,
        "api_proxy_url": DEFAULT_PROXY_URL,
        "download_proxy_enabled": False,
        "download_proxy_url": DEFAULT_PROXY_URL,
        "proxy_enabled": False,
        "proxy_url": DEFAULT_PROXY_URL,
        "auth_enabled": False,
        "username": "",
        "password": "",
        "auth_token": "",
        "auth_token_saved_at": "",
        "preferred_quality": "Source",  # Source / 540 / 360
        "auto_login": True,
        "skip_existing_files": True,
        "filename_template": DEFAULT_FILENAME_TEMPLATE,
        "ui_language": "zh_CN",
        "filter_enabled": False,
        "filter_min_likes_enabled": False,
        "filter_min_likes": 0,
        "filter_min_views_enabled": False,
        "filter_min_views": 0,
        "filter_date_enabled": False,
        "filter_start_date": "1970-01-01",
        "filter_end_date": "",
        "filter_include_tags_enabled": False,
        "filter_include_tags": "",
        "filter_exclude_tags_enabled": False,
        "filter_exclude_tags": "",
        "filter_title_include": "",
        "filter_title_exclude": "",
        "search_limit_enabled": True,
        "search_limit_count": 100,
        "search_history_limit": 20,
        "search_auto_search_enabled": True,
        "search_default_source": "iwara",  # iwara / oreno3d / hanime1
        "hanime1_enabled": False,
        "hanime1_remembered": False,  # only the opt-in flag; the OS owns the session
        "asmr_remembered": False,  # the same for the ASMR.one sign-in (its token is in secure storage)
        "asmr_auto_mark": True,  # playing an unmarked work marks it "Listening" on the signed-in account
        "hanime1_download_quality": "Source",
        "hanime1_preview_quality": "Source",
        # ASMR.one audio works (opt-in like Hanime1). "" picks the fastest working mirror.
        "asmr_enabled": False,
        "asmr_api_base": "",  # "" automatic, one of the mirrors, or "custom" (asmr_custom_server)
        "asmr_custom_server": "",  # a self-hosted Kikoeru server's address
        "asmr_server_remembered": "",  # self-hosted servers whose sign-in is kept, one address a line
        "asmr_format_order": "mp3,flac,wav,m4a,opus,aac,ogg",
        "asmr_download_subtitles": True,
        "asmr_download_texts": True,
        "asmr_download_images": True,
        "asmr_folder_template": "ASMR/{rjid} {title}",
        # Jellyfin and Emby media servers (opt-in): one server and one account each. The token is in
        # secure storage; the device id stays the same so the server keeps one device entry.
        # Downloads that follow the rule's file name template go into a folder per site (Iwara/, Hanime1/).
        # On for new installations; one that already had settings keeps its layout (see migration).
        "download_site_folders": True,
        # Each site's folder below the download folder (Settings → the site): a name or a relative path.
        "site_folder_iwara": "Iwara",
        "site_folder_hanime1": "Hanime1",
        "site_folder_jellyfin": "Jellyfin",
        "site_folder_emby": "Emby",
        # The local play history (core/play_history.py): on, the sites left out ("iwara,asmr"), the
        # "Continue" row on Home; privacy: the system's media controls and the recent-apps preview hide
        # what plays.
        "play_history_enabled": True,
        "play_history_off_sites": "",
        "play_history_continue_row": True,
        "audio_restore_queue": True,  # put the last ASMR work back in the bar (paused) at start-up
        "privacy_mode": False,
        # Jellyfin / Emby playback (ui/components/player_extras.py): intros and credits "button" / "auto" /
        # "off"; the next episode after a countdown (seconds; 0 waits for a tap); "Still watching?" after
        # that many episodes in a row (0: never); a series' subtitle language kept for its next episodes.
        "media_skip_segments": "button",
        "media_next_countdown": 10,
        "media_still_watching": 3,
        "media_subtitle_memory": True,
        "jellyfin_enabled": False,
        "jellyfin_server": "",
        "jellyfin_remembered": False,
        "emby_enabled": False,
        "emby_server": "",
        "emby_remembered": False,
        "mediaserver_device_id": "",
        "search_chinese_via_oreno3d": True,
        "media_click_action": "select",  # select / detail / play / none
        "media_double_click_action": "detail",
        "hanime1_media_click_action": "detail",  # Hanime1 cards: a streaming site, so a click opens the video
        "aria2_rpc_enabled": False,
        "aria2_rpc_url": "http://127.0.0.1:6800/jsonrpc",
        "aria2_rpc_token": "",
        # aria2 runs on another machine (NAS / server): files are written to
        # ``aria2_remote_dir`` on that machine, never to the local download folder.
        "aria2_remote_enabled": False,
        "aria2_remote_dir": "",  # download root as the aria2 host sees it, e.g. /volume1/iwara
        "aria2_remote_mount_dir": "",  # optional: the same folder mounted here (SMB/NFS), e.g. /Volumes/iwara
        "aria2_remote_http_base": "",  # optional: http(s) URL serving that folder, for streaming
        "download_video_file": True,
        "download_thumbnail": False,
        "collect_nfo_info": False,
        "mark_submitted_as_downloaded": False,
        "record_to_history": True,
        "subscription_prompt_mode": "ask",  # ask / always / never
        "completed_task_click_action": "folder",
        "subscription_auto_refresh_enabled": False,
        "subscription_refresh_interval_minutes": 30,
        "desktop_notifications_enabled": True,
        "subscription_auto_enqueue_enabled": False,
        "subscription_auto_enqueue_rule_id": "__builtin_default__",
        # Added videos wait on the download workbench for confirmation, except:
        "direct_download_single": True,  # one downloadable video starts at once
        "subscription_auto_enqueue_confirm": False,  # automation also waits for confirmation
        "global_speed_limit_enabled": False,
        "global_speed_limit_kib": 0,
        # Built-in downloader connections per file (core/download/segmented.py); 1 keeps a single stream.
        "native_download_connections": 4,
        "download_schedule_enabled": False,
        "download_schedule_start": "00:00",
        "download_schedule_end": "00:00",
        "update_check_enabled": True,
        "update_last_prompted_version": "",
        "theme_mode": "auto",  # auto / light / dark
        "ui_font_family": "",  # empty: platform-adaptive stack, see ui/style/fonts
        "request_min_interval_ms": 200,  # spacing between API requests per host
        "request_max_retries": 2,  # retries for 429/5xx and transient network errors
        "x_version_salts": "",  # extra X-Version salts (comma separated), tried first
        "minimize_to_tray": False,
        "startup_page": "home",  # home / subscriptions / search / download / repair / history / tools / rules / settings
        "shortcut_overrides": "{}",  # JSON {action_id: "Ctrl+K"}, see ui/shortcuts/catalog
        "preview_player_mode": "system",  # system / builtin / custom
        "preview_player_command": "",  # custom player, "{file}" is the video path
        "preview_quality": "auto",  # auto (original when signed in, else 540) / Source / 540 / 360 for streaming
        "playback_resume_enabled": True,  # continue a video where the built-in player stopped
        "playback_background_enabled": False,  # keep playing after leaving the app / locking the screen (Android), minimized (desktop)
        "playback_mini_player_enabled": True,  # leaving a playing video's page keeps it playing in a small window
        "playback_rate": 1.0,  # the built-in player's speed, kept for the next video
        "playback_auto_pip_enabled": True,  # Android: leaving the app during playback shrinks the video to a window
        "playback_listen_mode": False,  # listen mode: sound goes on with the screen off or the app left, no picture-in-picture
        "playback_volume": 100,  # the built-in player's volume (desktop), kept for the next video
        "playback_fullscreen_orientation": "auto",  # phones: auto (by the video's shape) / landscape / portrait
        "iwara_site": "tv",  # tv / ai: the site browsing follows, see core/site
        "mcp_enabled": False,  # AI agents may manage the app (app/mcp)
        "mcp_port": 8571,  # where the desktop app listens (127.0.0.1 only); a server answers on its own port
        "mcp_issue_reports": False,  # … and post bug reports to GitHub by themselves
        "ffmpeg_path": "",  # empty: find ffmpeg on PATH / usual install folders, see core/tools/ffmpeg
    }

    def __init__(self):
        self._data_dir = _app_data_dir()
        self._config_path = os.path.join(self._data_dir, "config.ini")
        self._history_db_path = os.path.join(self._data_dir, "history.db")
        self._image_cache_dir = ""

        self._qs = open_settings(self._config_path)
        self._existing_install = bool(self._qs.allKeys())
        # QSettings is reentrant, not thread-safe: the download watchdog and
        # subscription workers read settings while the GUI thread writes them.
        self._lock = threading.RLock()
        self._defer = 0
        self._pending_sync = False
        self._migrate_download_dir_if_needed()
        self._migrate_split_proxy_settings()
        self._migrate_filename_template_if_needed()
        self._migrate_site_folders()

        # Ensure default download directory exists
        os.makedirs(self.download_dir, exist_ok=True)

    def _migrate_download_dir_if_needed(self):
        """Normalize old local folder name 'downloads' to new default './download'."""
        current = str(self._qs.value("download_dir", self._DEFAULTS["download_dir"]))
        app_root = Path(_app_root_dir()).resolve()
        old_local = app_root / "downloads"
        new_local = default_download_dir()

        try:
            cur_path = Path(current).resolve()
        except Exception:
            return

        if cur_path == old_local and not self._qs.value("_migrated_download_dir_v2", False):
            self._qs.setValue("download_dir", str(new_local))
            self._qs.setValue("_migrated_download_dir_v2", True)
            self._qs.sync()

    def _migrate_split_proxy_settings(self):
        """Split the old single proxy into API and download proxy settings."""
        legacy_enabled_present = self._qs.contains("proxy_enabled")
        legacy_url_present = self._qs.contains("proxy_url")
        legacy_enabled = self._coerce_bool(
            self._qs.value("proxy_enabled", self._DEFAULTS["proxy_enabled"])
        )
        legacy_url = str(
            self._qs.value("proxy_url", self._DEFAULTS["proxy_url"])
            or self._DEFAULTS["proxy_url"]
        )

        if not self._qs.contains("api_proxy_enabled"):
            self._qs.setValue("api_proxy_enabled", self._DEFAULTS["api_proxy_enabled"])
        if not self._qs.contains("api_proxy_url"):
            self._qs.setValue(
                "api_proxy_url",
                legacy_url if legacy_url_present else self._DEFAULTS["api_proxy_url"],
            )
        if not self._qs.contains("download_proxy_enabled"):
            self._qs.setValue(
                "download_proxy_enabled",
                legacy_enabled if legacy_enabled_present else self._DEFAULTS["download_proxy_enabled"],
            )
        if not self._qs.contains("download_proxy_url"):
            self._qs.setValue(
                "download_proxy_url",
                legacy_url if legacy_url_present else self._DEFAULTS["download_proxy_url"],
            )
        self._qs.sync()

    def _migrate_filename_template_if_needed(self):
        """Move untouched legacy defaults to the stable-author template."""

        current = str(self._qs.value("filename_template", "") or "").strip()
        if current in LEGACY_FILENAME_TEMPLATES:
            self._qs.setValue("filename_template", DEFAULT_FILENAME_TEMPLATE)
            self._qs.sync()

    def _migrate_site_folders(self):
        """Per-site folders arrived in 1.6.1: an installation from before keeps its files where they go now,
        and a new one writes its choice down at once (its next start is no longer a new installation)."""
        if not self._qs.contains("download_site_folders"):
            self._qs.setValue("download_site_folders", not self._existing_install)
            self._qs.sync()

    # ── helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _coerce_bool(value) -> bool:
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes")
        return bool(value)

    def _get(self, key: str):
        default = self._DEFAULTS[key]
        with self._lock:
            try:
                value = self._qs.value(key, default)
            except RuntimeError:
                # Background watchdogs can poll once more while the
                # interpreter tears QSettings down at exit.
                value = default
        # QSettings serialises bools as strings on Windows
        if isinstance(default, bool):
            return self._coerce_bool(value)
        if isinstance(default, int):
            return int(value)
        return value

    def _unchanged(self, key: str, value) -> bool:
        """True when ``value`` is what is already stored (or the default, if never stored)."""

        stored = self._qs.value(key, None)
        if stored is None:
            stored = self._DEFAULTS.get(key)
            if stored is None:
                return False
        if isinstance(value, bool):
            return self._coerce_bool(stored) == value
        return str(stored) == str(value)

    @contextmanager
    def deferred_sync(self):
        """Write many settings with one disk sync at the end instead of one each."""

        with self._lock:
            self._defer += 1
        try:
            yield
        finally:
            with self._lock:
                self._defer -= 1
                if self._defer == 0 and self._pending_sync:
                    self._pending_sync = False
                    self._qs.sync()

    def _flush(self):
        if self._defer:
            self._pending_sync = True
        else:
            self._qs.sync()

    def _set(self, key: str, value):
        with self._lock:
            if self._unchanged(key, value):
                return  # re-applying the same rule must not rewrite the file
            self._qs.setValue(key, value)
            self._flush()

    def get_ui_value(self, key: str, default=""):
        with self._lock:
            return self._qs.value(f"ui/{key}", default)

    def get_ui_flag(self, key: str, default: bool = False) -> bool:
        """A saved on/off value: the INI file gives back ``'false'`` / ``'true'``, which ``bool()`` reads as True."""
        return self._coerce_bool(self.get_ui_value(key, default))

    def set_ui_value(self, key: str, value, *, sync: bool = True):
        with self._lock:
            full = f"ui/{key}"
            stored = self._qs.value(full, None)
            if stored is not None and str(stored) == str(value):
                return
            self._qs.setValue(full, value)
            if sync:
                self._flush()

    def sync(self):
        with self._lock:
            self._qs.sync()

    # ── properties ───────────────────────────────────────────────────────────

    download_dir = _Setting()

    max_concurrent = _Setting()

    @property
    def task_stall_timeout_seconds(self) -> int:
        return max(0, min(3600, self._get("task_stall_timeout_seconds")))

    @task_stall_timeout_seconds.setter
    def task_stall_timeout_seconds(self, v: int):
        self._set("task_stall_timeout_seconds", max(0, min(3600, int(v))))

    auto_restore_stalled_cancelled = _Setting()

    auto_retry_failed_enabled = _Setting()

    @property
    def auto_retry_failed_max_attempts(self) -> int:
        return max(1, min(20, self._get("auto_retry_failed_max_attempts")))

    @auto_retry_failed_max_attempts.setter
    def auto_retry_failed_max_attempts(self, v: int):
        self._set("auto_retry_failed_max_attempts", max(1, min(20, int(v))))

    auto_retry_failed_immediately = _Setting()

    auto_retry_failed_retry_keywords = _Setting()

    auto_retry_failed_skip_keywords = _Setting()

    api_proxy_enabled = _Setting()

    api_proxy_url = _Setting()

    download_proxy_enabled = _Setting()

    download_proxy_url = _Setting()

    proxy_enabled = _Setting()

    proxy_url = _Setting()

    auth_enabled = _Setting()

    username = _Setting()

    password = _Setting()

    auth_token = _Setting()

    auth_token_saved_at = _Setting()

    preferred_quality = _Setting()

    auto_login = _Setting()

    skip_existing_files = _Setting()

    filename_template = _Setting()

    @property
    def app_data_dir(self) -> str:
        return self._data_dir

    @property
    def image_cache_dir(self) -> str:
        """Covers, thumbnails and avatars: ``<data>/img`` unless the phone moved them (not saved)."""
        return self._image_cache_dir or os.path.join(self._data_dir, "img")

    @image_cache_dir.setter
    def image_cache_dir(self, path: str) -> None:
        self._image_cache_dir = str(path or "")

    @property
    def config_path(self) -> str:
        return self._config_path

    @property
    def history_db_path(self) -> str:
        return self._history_db_path

    ui_language = _Setting()

    ui_font_family = _Setting()

    filter_enabled = _Setting()

    filter_min_likes_enabled = _Setting()

    filter_min_likes = _Setting()

    filter_min_views_enabled = _Setting()

    filter_min_views = _Setting()

    filter_date_enabled = _Setting()

    filter_start_date = _Setting()

    filter_end_date = _Setting()

    filter_include_tags_enabled = _Setting()

    filter_include_tags = _Setting()

    filter_exclude_tags_enabled = _Setting()

    filter_exclude_tags = _Setting()

    filter_title_include = _Setting()

    filter_title_exclude = _Setting()

    search_limit_enabled = _Setting()

    search_limit_count = _Setting()

    @property
    def search_history_limit(self) -> int:
        """Maximum number of recent searches retained in the UI history."""

        try:
            value = int(self._get("search_history_limit"))
        except (TypeError, ValueError):
            value = 20
        return max(1, min(100, value))

    @search_history_limit.setter
    def search_history_limit(self, v: int):
        try:
            value = int(v)
        except (TypeError, ValueError):
            value = 20
        self._set("search_history_limit", max(1, min(100, value)))

    search_auto_search_enabled = _Setting()

    hanime1_enabled = _Setting()
    hanime1_remembered = _Setting()
    asmr_remembered = _Setting()
    asmr_auto_mark = _Setting()
    hanime1_download_quality = _Setting()
    hanime1_preview_quality = _Setting()

    asmr_enabled = _Setting()
    asmr_api_base = _Setting()
    asmr_custom_server = _Setting()
    asmr_server_remembered = _Setting()
    asmr_format_order = _Setting()
    asmr_download_subtitles = _Setting()
    asmr_download_texts = _Setting()
    asmr_download_images = _Setting()
    asmr_folder_template = _Setting()

    download_site_folders = _Setting()
    site_folder_iwara = _Setting()
    site_folder_hanime1 = _Setting()
    site_folder_jellyfin = _Setting()
    site_folder_emby = _Setting()
    play_history_enabled = _Setting()
    play_history_off_sites = _Setting()
    play_history_continue_row = _Setting()
    audio_restore_queue = _Setting()
    privacy_mode = _Setting()
    media_skip_segments = _Setting()
    media_next_countdown = _Setting()
    media_still_watching = _Setting()
    media_subtitle_memory = _Setting()
    jellyfin_enabled = _Setting()
    jellyfin_server = _Setting()
    jellyfin_remembered = _Setting()
    emby_enabled = _Setting()
    emby_server = _Setting()
    emby_remembered = _Setting()
    mediaserver_device_id = _Setting()

    @property
    def search_default_source(self) -> str:
        """The search engine the Search page starts on."""

        from .core.providers import normalize_search_source

        return normalize_search_source(self._get("search_default_source"))

    @search_default_source.setter
    def search_default_source(self, v: str):
        from .core.providers import normalize_search_source

        self._set("search_default_source", normalize_search_source(v))

    # Video keyword searches written in Chinese go to Oreno3D, whose index
    # carries Chinese titles and tags; Iwara's own search rarely matches them.
    search_chinese_via_oreno3d = _Setting()

    MEDIA_CLICK_ACTIONS = ("select", "detail", "play", "none")

    @property
    def media_click_action(self) -> str:
        """What a click on a Search / subscription / author result does."""

        value = str(self._get("media_click_action") or "").strip().casefold()
        return value if value in self.MEDIA_CLICK_ACTIONS else "select"

    @media_click_action.setter
    def media_click_action(self, v: str):
        value = str(v or "").strip().casefold()
        self._set("media_click_action", value if value in self.MEDIA_CLICK_ACTIONS else "select")

    @property
    def hanime1_media_click_action(self) -> str:
        """A click on a Hanime1 card (double clicks share ``media_double_click_action``)."""

        value = str(self._get("hanime1_media_click_action") or "").strip().casefold()
        return value if value in self.MEDIA_CLICK_ACTIONS else "detail"

    @hanime1_media_click_action.setter
    def hanime1_media_click_action(self, v: str):
        value = str(v or "").strip().casefold()
        self._set("hanime1_media_click_action", value if value in self.MEDIA_CLICK_ACTIONS else "detail")

    @property
    def media_double_click_action(self) -> str:
        value = str(self._get("media_double_click_action") or "").strip().casefold()
        return value if value in self.MEDIA_CLICK_ACTIONS else "detail"

    @media_double_click_action.setter
    def media_double_click_action(self, v: str):
        value = str(v or "").strip().casefold()
        self._set("media_double_click_action", value if value in self.MEDIA_CLICK_ACTIONS else "detail")

    aria2_rpc_enabled = _Setting()

    aria2_rpc_url = _Setting()

    aria2_rpc_token = _Setting()

    aria2_remote_enabled = _Setting()

    @property
    def aria2_remote_dir(self) -> str:
        return str(self._get("aria2_remote_dir") or "").strip()

    @aria2_remote_dir.setter
    def aria2_remote_dir(self, v: str):
        self._set("aria2_remote_dir", str(v or "").strip())

    @property
    def aria2_remote_mount_dir(self) -> str:
        return str(self._get("aria2_remote_mount_dir") or "").strip()

    @aria2_remote_mount_dir.setter
    def aria2_remote_mount_dir(self, v: str):
        self._set("aria2_remote_mount_dir", str(v or "").strip())

    @property
    def aria2_remote_http_base(self) -> str:
        return str(self._get("aria2_remote_http_base") or "").strip()

    @aria2_remote_http_base.setter
    def aria2_remote_http_base(self, v: str):
        self._set("aria2_remote_http_base", str(v or "").strip())

    download_video_file = _Setting()

    download_thumbnail = _Setting()

    collect_nfo_info = _Setting()

    mark_submitted_as_downloaded = _Setting()

    record_to_history = _Setting()

    @property
    def subscription_prompt_mode(self) -> str:
        mode = str(self._get("subscription_prompt_mode") or "ask").lower()
        return mode if mode in ("ask", "always", "never") else "ask"

    @subscription_prompt_mode.setter
    def subscription_prompt_mode(self, v: str):
        mode = str(v or "ask").lower()
        self._set("subscription_prompt_mode", mode if mode in ("ask", "always", "never") else "ask")

    completed_task_click_action = _Setting()

    subscription_auto_refresh_enabled = _Setting()

    @property
    def subscription_refresh_interval_minutes(self) -> int:
        return max(1, min(24 * 60, self._get("subscription_refresh_interval_minutes")))

    @subscription_refresh_interval_minutes.setter
    def subscription_refresh_interval_minutes(self, v: int):
        self._set("subscription_refresh_interval_minutes", max(1, min(24 * 60, int(v))))

    desktop_notifications_enabled = _Setting()

    subscription_auto_enqueue_enabled = _Setting()

    direct_download_single = _Setting()

    subscription_auto_enqueue_confirm = _Setting()

    @property
    def subscription_auto_enqueue_rule_id(self) -> str:
        return str(self._get("subscription_auto_enqueue_rule_id") or "__builtin_default__")

    @subscription_auto_enqueue_rule_id.setter
    def subscription_auto_enqueue_rule_id(self, v: str):
        self._set("subscription_auto_enqueue_rule_id", str(v or "__builtin_default__"))

    global_speed_limit_enabled = _Setting()

    @property
    def global_speed_limit_kib(self) -> int:
        return max(0, min(10 * 1024 * 1024, self._get("global_speed_limit_kib")))

    @global_speed_limit_kib.setter
    def global_speed_limit_kib(self, v: int):
        self._set("global_speed_limit_kib", max(0, min(10 * 1024 * 1024, int(v))))

    @property
    def native_download_connections(self) -> int:
        return max(1, min(16, int(self._get("native_download_connections") or 1)))

    @native_download_connections.setter
    def native_download_connections(self, v: int):
        self._set("native_download_connections", max(1, min(16, int(v))))

    @classmethod
    def use_defaults(cls, **values) -> None:
        """Other defaults for settings never saved (tools and tests)."""
        unknown = set(values) - set(cls._DEFAULTS)
        if unknown:
            raise KeyError(f"unknown settings: {sorted(unknown)}")
        cls._DEFAULTS.update(values)

    download_schedule_enabled = _Setting()

    @property
    def download_schedule_start(self) -> str:
        return str(self._get("download_schedule_start") or "00:00")

    @download_schedule_start.setter
    def download_schedule_start(self, v: str):
        self._set("download_schedule_start", str(v or "00:00"))

    @property
    def download_schedule_end(self) -> str:
        return str(self._get("download_schedule_end") or "00:00")

    @download_schedule_end.setter
    def download_schedule_end(self, v: str):
        self._set("download_schedule_end", str(v or "00:00"))

    update_check_enabled = _Setting()

    @property
    def update_last_prompted_version(self) -> str:
        return str(self._get("update_last_prompted_version") or "")

    @update_last_prompted_version.setter
    def update_last_prompted_version(self, v: str):
        self._set("update_last_prompted_version", str(v or ""))

    mcp_enabled = _Setting()

    @property
    def mcp_port(self) -> int:
        return max(1024, min(65535, int(self._get("mcp_port"))))

    @mcp_port.setter
    def mcp_port(self, v: int):
        self._set("mcp_port", max(1024, min(65535, int(v))))

    mcp_issue_reports = _Setting()

    request_min_interval_ms = _Setting()
    request_max_retries = _Setting()
    x_version_salts = _Setting()
    minimize_to_tray = _Setting()
    startup_page = _Setting()
    shortcut_overrides = _Setting()
    preview_player_mode = _Setting()
    preview_player_command = _Setting()
    preview_quality = _Setting()
    playback_resume_enabled = _Setting()
    playback_background_enabled = _Setting()
    playback_mini_player_enabled = _Setting()
    playback_rate = _Setting()
    playback_auto_pip_enabled = _Setting()

    playback_listen_mode = _Setting()

    FULLSCREEN_ORIENTATIONS = ("auto", "landscape", "portrait")

    @property
    def playback_volume(self) -> int:
        try:
            value = int(self._get("playback_volume"))
        except (TypeError, ValueError):
            return 100
        return max(0, min(100, value))

    @playback_volume.setter
    def playback_volume(self, v):
        try:
            value = int(round(float(v)))
        except (TypeError, ValueError):
            value = 100
        self._set("playback_volume", max(0, min(100, value)))

    @property
    def playback_fullscreen_orientation(self) -> str:
        value = str(self._get("playback_fullscreen_orientation") or "").strip().casefold()
        return value if value in self.FULLSCREEN_ORIENTATIONS else "auto"

    @playback_fullscreen_orientation.setter
    def playback_fullscreen_orientation(self, v: str):
        value = str(v or "").strip().casefold()
        self._set("playback_fullscreen_orientation", value if value in self.FULLSCREEN_ORIENTATIONS else "auto")
    ffmpeg_path = _Setting()
    iwara_site = _Setting()

    @property
    def theme_mode(self) -> str:
        mode = str(self._get("theme_mode") or "auto").strip().lower()
        return mode if mode in ("auto", "light", "dark") else "auto"

    @theme_mode.setter
    def theme_mode(self, v: str):
        mode = str(v or "auto").strip().lower()
        self._set("theme_mode", mode if mode in ("auto", "light", "dark") else "auto")


# Module-level singleton
app_config = AppConfig()
