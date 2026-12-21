import 'dart:async';

import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';

/// Android picture-in-picture, background playback and media controls for the built-in player.
///
/// The app's MainActivity (scripts/tools/android/PlaybackBridge.kt) owns the
/// window, the playback service and its media session; this side tells it which
/// player is current, what it plays, where it is and whether it plays, and
/// follows the commands of the picture-in-picture window, the notification, the
/// system's media controls and headset buttons. In picture-in-picture the whole
/// app window shrinks, so an overlay shows only the video while it lasts.
class PlayerAndroid {
  PlayerAndroid._() {
    if (supported) _channel.setMethodCallHandler(_handle);
  }

  static final PlayerAndroid instance = PlayerAndroid._();
  static const _channel = MethodChannel('iwaratool/playback');

  static bool get supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  final List<PlayerSession> _sessions = [];
  OverlayEntry? _overlay;
  PlayerSession? _shown;
  bool _inPip = false;

  PlayerSession? get _current => _sessions.isEmpty ? null : _sessions.last;

  PlayerSession attach(Player player, VideoController controller) {
    final session = PlayerSession._(this, player, controller);
    _sessions.add(session);
    return session;
  }

  void _detach(PlayerSession session) {
    final wasCurrent = identical(session, _current);
    _sessions.remove(session);
    if (identical(_shown, session)) _hideOverlay();
    if (wasCurrent) _push();
  }

  void _promote(PlayerSession session) {
    if (identical(session, _current)) return;
    _sessions.remove(session);
    _sessions.add(session);
  }

  /// Tells the activity what the current player is doing.
  void _push() {
    if (!supported) return;
    final session = _current;
    final player = session?.player;
    final width = player?.state.width ?? 0;
    final height = player?.state.height ?? 0;
    final position = player?.state.position ?? Duration.zero;
    session?._pushed(position);
    unawaited(_channel.invokeMethod('update', {
      'active': session != null,
      'playing': player?.state.playing ?? false,
      'title': session?.title ?? '',
      'subtitle': session?.subtitle ?? '',
      'lyrics': session?.lyrics ?? '',
      'background': session?.background ?? false,
      'autoPip': session?.autoPip ?? false,
      'width': width,
      'height': height,
      'position': position.inMilliseconds,
      'duration': player?.state.duration.inMilliseconds ?? 0,
      'rate': player?.state.rate ?? 1.0,
      'canPrevious': session?.canPrevious ?? false,
      'canNext': session?.canNext ?? false,
    }).catchError((Object error) {
      debugPrint('Updating playback state failed: $error');
    }));
  }

  Future<bool> _enter(PlayerSession session) async {
    if (!supported) return false;
    _promote(session);
    _push();
    try {
      return await _channel.invokeMethod<bool>('enterPip') ?? false;
    } catch (error) {
      debugPrint('Entering picture-in-picture failed: $error');
      return false;
    }
  }

  Future<dynamic> _handle(MethodCall call) async {
    final session = _current;
    switch (call.method) {
      case 'pip':
        final args = (call.arguments as Map?) ?? const {};
        _inPip = args['active'] == true;
        if (_inPip) {
          _showOverlay();
        } else {
          _hideOverlay();
          // The window was closed rather than expanded: stop like a player would.
          if (args['dismissed'] == true) await session?.player.pause();
        }
        break;
      case 'command':
        final player = session?.player;
        if (player == null) return null;
        final command = call.arguments as String? ?? '';
        if (command.startsWith('seek:')) {
          final ms = int.tryParse(command.substring(5));
          if (ms != null) await player.seek(Duration(milliseconds: ms));
          break;
        }
        switch (command) {
          case 'next':
          case 'previous':
            await session!._step(command);
            break;
          case 'lyrics_lock':
          case 'lyrics_off':
            session!._tell(command);
            break;
          case 'toggle':
            await player.playOrPause();
            break;
          case 'play':
            await player.play();
            break;
          case 'pause':
          case 'stop':
            await player.pause();
            break;
          case 'rewind':
            await _seekBy(player, -10);
            break;
          case 'forward':
            await _seekBy(player, 10);
            break;
        }
        break;
    }
    return null;
  }

  Future<void> _seekBy(Player player, int seconds) async {
    final duration = player.state.duration;
    var target = player.state.position + Duration(seconds: seconds);
    if (target < Duration.zero) target = Duration.zero;
    if (duration > Duration.zero && target > duration) target = duration;
    await player.seek(target);
  }

  void _showOverlay() {
    final session = _current;
    final context = session?.context;
    if (session == null || context == null || !context.mounted) return;
    if (identical(_shown, session) && _overlay != null) return;
    _hideOverlay();
    final overlay = Overlay.maybeOf(context, rootOverlay: true);
    if (overlay == null) return;
    final entry = OverlayEntry(
      builder: (_) => Positioned.fill(
        child: ColoredBox(
          color: const Color(0xFF000000),
          child: Video(
            controller: session.controller,
            controls: NoVideoControls,
            wakelock: false,
            pauseUponEnteringBackgroundMode: false,
            fill: const Color(0xFF000000),
          ),
        ),
      ),
    );
    overlay.insert(entry);
    _overlay = entry;
    _shown = session;
  }

  void _hideOverlay() {
    _overlay?.remove();
    _overlay = null;
    _shown = null;
  }
}

/// One mounted Video control as the Android side sees it.
class PlayerSession {
  PlayerSession._(this._owner, this.player, this.controller) {
    _subscriptions.addAll([
      player.stream.playing.listen((playing) {
        if (playing) _owner._promote(this);
        _changed();
      }),
      player.stream.width.listen((_) => _changed()),
      player.stream.height.listen((_) => _changed()),
      player.stream.duration.listen((_) => _changed()),
      player.stream.rate.listen((_) => _changed()),
      player.stream.playlist.listen((_) => _changed()),
      player.stream.position.listen(_moved),
    ]);
  }

  final PlayerAndroid _owner;
  final Player player;
  final VideoController controller;
  final List<StreamSubscription> _subscriptions = [];
  BuildContext? context;
  Control? _control;
  String title = '';
  String subtitle = '';
  String lyrics = '';
  bool background = false;
  bool autoPip = false;
  bool? _hasPrevious;
  bool? _hasNext;
  Duration _pushedPosition = Duration.zero;
  DateTime _pushedAt = DateTime.now();

  /// The page says whether a previous / next item exists; otherwise the playlist does.
  bool get canPrevious => _hasPrevious ?? player.state.playlist.index > 0;
  bool get canNext =>
      _hasNext ??
      player.state.playlist.index < player.state.playlist.medias.length - 1;

  void _changed() {
    if (identical(this, _owner._current)) _owner._push();
  }

  void _pushed(Duration position) {
    _pushedPosition = position;
    _pushedAt = DateTime.now();
  }

  /// The system extrapolates the position from the last report: report again
  /// only when it jumped (a seek, a stall), not on every tick.
  void _moved(Duration position) {
    if (!identical(this, _owner._current)) return;
    var expected = _pushedPosition;
    if (player.state.playing) {
      final elapsed = DateTime.now().difference(_pushedAt).inMilliseconds;
      expected += Duration(milliseconds: (elapsed * player.state.rate).round());
    }
    if ((position - expected).inMilliseconds.abs() > 2000) _owner._push();
  }

  /// Previous / next: the page's own when it listens (a queue with its own
  /// rules), else the playlist's.
  Future<void> _step(String which) async {
    final control = _control;
    if (control != null && control.hasEventHandler('media_command')) {
      control.triggerEvent('media_command', which);
      return;
    }
    if (which == 'next') {
      await player.next();
    } else {
      await player.previous();
    }
  }

  void _tell(String command) => _control?.triggerEvent('media_command', command);

  /// The "display over other apps" permission; [ask] opens its settings page when it is off.
  Future<bool> overlayAllowed(bool ask) async =>
      await PlayerAndroid._channel
          .invokeMethod<bool>('overlayAllowed', ask) ??
      false;

  Future<void> resetOverlay() =>
      PlayerAndroid._channel.invokeMethod('resetOverlay');

  /// Takes the switches the Python side sets on the control (``PlayerVideo``).
  void configure(Control control, BuildContext context) {
    this.context = context;
    if (!identical(control, _control)) {
      _control?.removeListener(_read);
      _control = control;
      // Nothing is built while the app is hidden, yet the notification and the
      // floating lyrics must follow: read the switches when they change.
      control.addListener(_read);
    }
    _read();
  }

  void _read() {
    final control = _control;
    if (control == null) return;
    final title = control.getString('title', '')!;
    final subtitle = control.getString('media_subtitle', '')!;
    final lyrics = control.getString('floating_lyrics', '')!;
    final background = control.getBool('background_playback', false)!;
    final autoPip = control.getBool('auto_picture_in_picture', false)!;
    final hasPrevious = control.getBool('has_previous');
    final hasNext = control.getBool('has_next');
    if (title == this.title &&
        subtitle == this.subtitle &&
        lyrics == this.lyrics &&
        background == this.background &&
        autoPip == this.autoPip &&
        hasPrevious == _hasPrevious &&
        hasNext == _hasNext) {
      return;
    }
    this.title = title;
    this.subtitle = subtitle;
    this.lyrics = lyrics;
    this.background = background;
    this.autoPip = autoPip;
    _hasPrevious = hasPrevious;
    _hasNext = hasNext;
    _changed();
  }

  Future<bool> enterPictureInPicture() => _owner._enter(this);

  void dispose() {
    for (final subscription in _subscriptions) {
      unawaited(subscription.cancel());
    }
    _subscriptions.clear();
    context = null;
    _control?.removeListener(_read);
    _control = null;
    _owner._detach(this);
  }
}

/// Fullscreen that keeps a portrait video upright on phones; media_kit's
/// default always turns the screen to landscape.
///
/// [orientation] is the player's choice (``PlayerVideo.fullscreen_orientation``):
/// ``auto`` follows the video's shape, ``landscape`` / ``portrait`` force it.
Future<void> enterPlayerFullscreen(Player player,
    [String orientation = 'auto']) async {
  final width = player.state.width ?? 0;
  final height = player.state.height ?? 0;
  final portrait = orientation == 'portrait' ||
      (orientation == 'auto' && width > 0 && height > width);
  final mobile = !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.android ||
          defaultTargetPlatform == TargetPlatform.iOS);
  if (mobile && portrait) {
    try {
      await Future.wait([
        SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky,
            overlays: []),
        SystemChrome.setPreferredOrientations([
          DeviceOrientation.portraitUp,
          DeviceOrientation.portraitDown,
        ]),
      ]);
    } catch (error) {
      debugPrint('Entering portrait fullscreen failed: $error');
    }
    return;
  }
  await defaultEnterNativeFullscreen();
}
