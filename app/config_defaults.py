"""Every setting ``config.ini`` can hold and its value until the user changes it (``app.config`` reads and writes them)."""
from __future__ import annotations

from .paths import default_download_dir

DEFAULT_FILENAME_TEMPLATE = "{author}/{YYYY-MM-DD}_{title}_{id}.mp4"
# Prefilled local proxy address: Clash Verge Rev's mixed port.  Both proxies
# start disabled, so requests follow the system proxy / TUN until the user
# turns one on, and any other port (such as older CFW's 7890) can be entered.
DEFAULT_PROXY_URL = "http://127.0.0.1:7897"


DEFAULTS = {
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
    "hanime1_address": "",  # one of hanime1.ADDRESSES; "" is the first
    "hanime1_remembered": False,  # only the opt-in flag; the OS owns the session
    "asmr_remembered": False,  # the same for the ASMR.one sign-in (its token is in secure storage)
    "asmr_auto_mark": True,  # playing an unmarked work marks it "Listening" on the signed-in account
    "hanime1_download_quality": "Source",
    "hanime1_preview_quality": "Source",
    "hanime1_subtitles": "",  # zht / zhs; "" follows the interface language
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
    # DLsite Play (opt-in): the audio works an account has bought, to listen to online. Its session is in
    # secure storage; this only says that one is kept.
    "dlsite_enabled": False,
    "dlsite_remembered": False,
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
    "site_order": "",  # the site menu's order, comma separated keys (core/providers); empty: as listed there
    "sites_hidden": "",  # Iwara hosts left out of the site menu
    "mcp_enabled": False,  # AI agents may manage the app (app/mcp)
    "mcp_port": 8571,  # where the desktop app listens (127.0.0.1 only); a server answers on its own port
    "mcp_issue_reports": False,  # … and post bug reports to GitHub by themselves
    "ffmpeg_path": "",  # empty: find ffmpeg on PATH / usual install folders, see core/tools/ffmpeg
}
