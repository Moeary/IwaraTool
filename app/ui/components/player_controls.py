"""Touch and desktop controls for the same built-in video player."""
# No ``from __future__ import annotations``: Flet reads ``on_volume_change``'s payload type at
# runtime, and a string annotation crashes the session when the event arrives.

from typing import Optional

import flet as ft
import flet_video as ftv

from ...i18n import tr
from ..icons import AppIcon

SEEK_STEP = 5000  # desktop buttons and double taps
LONG_SEEK_STEP = 10_000  # the phone's buttons beside play


@ft.control("Video")
class PlayerVideo(ftv.Video):
    """flet-video's ``Video`` with the switches the packaged Android client reads.

    Other clients ignore the extra properties.
    """

    background_playback: bool = False
    auto_picture_in_picture: bool = False
    fullscreen_orientation: str = "auto"  # auto (by the video's shape) / landscape / portrait
    media_subtitle: str = ""
    """The line under the title in Android's media controls (the subtitle line spoken, the work)."""
    floating_lyrics: str = ""
    """What Android draws over other apps while this plays in the background (``FloatingLyrics.overlay``)."""
    has_previous: Optional[bool] = None
    """Android's media controls offer previous (None: when the playlist has an earlier item)."""
    has_next: Optional[bool] = None
    """Android's media controls offer next (None: when the playlist has a later item)."""
    on_volume_change: Optional[ft.ControlEventHandler["PlayerVideo"]] = None
    """The player's volume (0–100) changed: its own button, a gesture or a key (packaged clients only)."""
    on_media_command: Optional[ft.ControlEventHandler["PlayerVideo"]] = None
    """Previous / next from Android's media controls or a headset (``data``: ``previous`` / ``next``).
    Without a handler the player steps through its playlist itself.  The floating lyrics' own buttons send
    ``lyrics_lock`` / ``lyrics_off``."""

    async def get_tracks(self) -> dict:
        """The file's audio tracks and the one playing (packaged clients; others raise)."""
        import json

        value = await self._invoke_method("get_tracks")
        data = json.loads(value) if isinstance(value, str) else {}
        return data if isinstance(data, dict) else {}

    async def set_audio_track(self, track_id: str) -> bool:
        """Switch to one of ``get_tracks``' audio tracks (packaged clients; others raise)."""
        return bool(await self._invoke_method("set_audio_track", {"id": str(track_id)}))

    async def arrange(self, order: list[int]) -> int:
        """Put the playlist in another order (``order``: the present places of its entries) while the one that
        plays goes on; where that one is then, -1 when nothing plays (packaged clients; others raise).
        ``playlist`` has to follow."""
        return int(await self._invoke_method("arrange_playlist", {"order": order}))

    async def floating_lyrics_allowed(self, *, ask: bool = False) -> bool:
        """Android lets the app draw over others; ``ask`` opens the system's switch when it does not."""
        return bool(await self._invoke_method("floating_lyrics_allowed", {"ask": ask}))

    async def reset_floating_lyrics(self) -> None:
        await self._invoke_method("reset_floating_lyrics")

    async def enter_picture_in_picture(self) -> bool:
        """Shrink the app to a floating window showing this video; False where unsupported."""
        return bool(await self._invoke_method("enter_picture_in_picture"))


def player_controls(mobile: bool, width: float, accent: str, extras: list[ft.Control], seek,
                    *, mini: bool = False) -> ftv.VideoControls:
    def jump(icon, label, offset, size=None):
        async def click(_event):
            await seek(offset)

        return ft.IconButton(icon=icon, icon_color=ft.Colors.WHITE, icon_size=size, tooltip=label, on_click=click)

    if mobile and mini:
        # On a small phone the entire video can be just 176 × 99 dp. The normal
        # two button bars alone take 112 dp, before the play button and scrubber.
        return ftv.MaterialVideoControls(
            visible_on_mount=True, volume_gesture=False, brightness_gesture=False,
            speed_up_on_long_press=False, seek_on_double_tap=False, initial_volume=1,
            seek_bar_position_color=accent, seek_bar_thumb_color=accent,
            button_bar_height=0, seek_bar_container_height=24, seek_bar_margin=ft.Padding.symmetric(horizontal=8),
            primary_button_bar=[ftv.VideoPlayOrPauseButton(icon_size=36)],
            top_button_bar=[], bottom_button_bar=[],
        )

    if mobile:
        return ftv.MaterialVideoControls(
            visible_on_mount=True,
            volume_gesture=True,
            brightness_gesture=True,
            seek_on_double_tap=True,
            seek_on_double_tap_layout_taps_ratios=[5, 1, 5],
            seek_on_double_tap_backward_duration=SEEK_STEP,
            seek_on_double_tap_forward_duration=SEEK_STEP,
            speed_up_on_long_press=True,
            speed_up_factor=2,
            initial_volume=1,
            seek_bar_position_color=accent,
            seek_bar_thumb_color=accent,
            primary_button_bar=[
                jump(AppIcon.REPLAY_TEN, tr("Back 10 seconds", "后退 10 秒", "10 秒戻る"), -LONG_SEEK_STEP, 32),
                ftv.VideoSpacer(),
                ftv.VideoPlayOrPauseButton(icon_size=44),
                ftv.VideoSpacer(),
                jump(AppIcon.FORWARD_TEN, tr("Forward 10 seconds", "前进 10 秒", "10 秒進む"), LONG_SEEK_STEP, 32),
            ],
            bottom_button_bar=[ftv.VideoPositionIndicator(), ftv.VideoSpacer(), *extras, ftv.VideoFullscreenButton()],
        )

    return ftv.MaterialDesktopVideoControls(
        visible_on_mount=True,
        play_and_pause_on_tap=True,
        seek_bar_position_color=accent,
        seek_bar_thumb_color=accent,
        top_button_bar=[
            jump(AppIcon.REPLAY_FIVE, tr("Back 5 seconds (←)", "后退 5 秒（←）", "5 秒戻る（←）"), -SEEK_STEP),
            jump(AppIcon.FORWARD_FIVE, tr("Forward 5 seconds (→)", "前进 5 秒（→）", "5 秒進む（→）"), SEEK_STEP),
        ],
        bottom_button_bar=[ftv.VideoPlayOrPauseButton(), ftv.VideoVolumeButton(slider_width=48 if width < 380 else None),
                           ftv.VideoPositionIndicator(),
                           ftv.VideoSpacer(), *extras, ftv.VideoFullscreenButton()],
    )
