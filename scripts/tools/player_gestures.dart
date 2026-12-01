import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';
import 'package:screen_brightness_platform_interface/screen_brightness_platform_interface.dart';

/// Connects the mobile controls to the player and the app window. Flet 1.1.3
/// parses the gesture switches but leaves both callbacks unset.
class PlayerGestures {
  PlayerGestures(this.player);

  final Player player;
  final _screen = ScreenBrightnessPlatform.instance;
  double _brightness = 0.5;
  bool _ready = false;
  bool _adjustedBrightness = false;

  bool get _mobile =>
      !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.android ||
          defaultTargetPlatform == TargetPlatform.iOS);

  bool get ready => !_mobile || _ready;

  Future<void> initialize() async {
    if (!_mobile) return;
    try {
      final brightness = await _screen.application;
      if (!_adjustedBrightness) _brightness = brightness;
    } catch (error) {
      debugPrint('Reading player brightness failed: $error');
    } finally {
      _ready = true;
    }
  }

  MaterialVideoControlsThemeData bind(MaterialVideoControlsThemeData theme) {
    if (!_mobile) return theme;
    return theme.copyWith(
      initialBrightness: _brightness,
      initialVolume: (player.state.volume / 100).clamp(0.0, 1.0),
      onVolumeChanged: (value) => unawaited(player.setVolume(value * 100)),
      onBrightnessChanged: (value) => unawaited(_setBrightness(value)),
    );
  }

  Future<void> _setBrightness(double value) async {
    _adjustedBrightness = true;
    _brightness = value;
    try {
      await _screen.setApplicationScreenBrightness(value.clamp(0.05, 1.0));
    } catch (error) {
      debugPrint('Changing player brightness failed: $error');
    }
  }

  Future<void> dispose() async {
    if (!_adjustedBrightness) return;
    try {
      await _screen.resetApplicationScreenBrightness();
    } catch (error) {
      debugPrint('Restoring player brightness failed: $error');
    }
  }
}
