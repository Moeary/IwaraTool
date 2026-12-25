// The audio player's subtitle panel, drawn and moved entirely on the client.
//
// Flet's own lists can only be told to scroll somewhere from Python, one round trip per step, and a
// mouse cannot drag them. Here a finger, mouse, trackpad and wheel all move the list directly, and it
// stops with the hand: however fast the flick, it is slowed within a line or so. While the track is
// followed, a new line starts a spring to the middle: the line itself leads, those after it leave a
// little later each, so the lines glide in one after another.
//
// Moving the list picks a line: the one in the middle stands out with its time, a hand's move comes to
// rest exactly on one, and once the list is still the track plays from there. Nothing to press. A jump
// of more than a few lines offers the way back for a moment, for a list moved by accident.
//
// A line can have its translation under it. Translations come in while the track plays: lines at the same
// times are the same lines with other words, and the list stays where it is.
//
// Python gives the lines and which one is spoken (``app/ui/components/lyrics_view.py``) and hears
// which line to play from. ``flet_build.py`` copies this file into every packaged client.
import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flet/flet.dart';
import 'package:flutter/foundation.dart' show listEquals;
import 'package:flutter/gestures.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';

class LyricsExtension extends FletExtension {
  @override
  Widget? createWidget(Key? key, Control control) =>
      control.type == 'LyricsView'
          ? LyricsControl(key: key, control: control)
          : null;
}

class LyricsControl extends StatefulWidget {
  const LyricsControl({super.key, required this.control});

  final Control control;

  @override
  State<LyricsControl> createState() => _LyricsControlState();
}

class _LyricsControlState extends State<LyricsControl> {
  final _view = GlobalKey<LyricsViewState>();
  String _source = '';
  List<String> _texts = const [];
  List<String> _unders = const [];
  List<int> _starts = const [];

  @override
  void initState() {
    super.initState();
    widget.control.addInvokeMethodListener(_invoke);
  }

  @override
  void dispose() {
    widget.control.removeInvokeMethodListener(_invoke);
    super.dispose();
  }

  Future<dynamic> _invoke(String name, dynamic args) async {
    if (name != 'get_offset') throw Exception('Unknown LyricsView method: $name');
    return _view.currentState?.offset ?? -1.0; // the packaged build's self-check
  }

  @override
  Widget build(BuildContext context) {
    final control = widget.control;
    final source = control.getString('lines', '')!;
    if (source != _source) {
      _source = source;
      final lines = source.isEmpty ? const [] : jsonDecode(source) as List;
      _texts = [for (final line in lines) '${line[1]}'];
      _unders = [for (final line in lines) line.length > 2 ? '${line[2]}' : ''];
      _starts = [for (final line in lines) (line[0] as num).toInt()];
    }
    final scheme = Theme.of(context).colorScheme;
    return LayoutControl(
      control: control,
      child: LyricsView(
        key: _view,
        texts: _texts,
        unders: _unders,
        starts: _starts,
        active: control.getInt('active', -1)!,
        near: control.getInt('near', -1)!,
        size: control.getDouble('text_size', 16)!,
        blur: control.getBool('blur', false)!,
        accent: control.getColor('accent', context, scheme.primary)!,
        color: control.getColor('color', context, scheme.onSurfaceVariant)!,
        chip: control.getColor('chip_color', context, scheme.primaryContainer)!,
        onChip:
            control.getColor('on_chip_color', context, scheme.onPrimaryContainer)!,
        backLabel: control.getString('back_label', '')!,
        onPlayFrom: (line) => control.triggerEvent('play_from', line),
      ),
    );
  }
}

/// How long the list is still before the track plays from the line in the middle: long enough to
/// take hold again for another flick, or for the next notch of a wheel.
const restAfterHand = Duration(milliseconds: 340);
const restAfterWheel = Duration(milliseconds: 550);

/// How long the way back is offered after a jump of at least [undoLines] lines.
const undoFor = Duration(seconds: 6);
const undoLines = 3;

/// How long a line asked for may take to be spoken before the track's own report counts again.
const seekPatience = Duration(milliseconds: 2500);

/// A list let go of in motion: how far on it looks for its line (so many seconds of its speed, up to
/// so many pixels), and how firmly it is braked.
const _carryFor = 0.04;
const _mostCarry = 44.0;
const _flick = 120.0; // pixels a second: slower, the hand had stopped
const _brake = 20.0; // it is on the line after about 5 / _brake seconds

const _gutter = 44.0; // each side: the pointer and the time of the line picked
const _widest = 720.0; // the lines and their gutters on a wide panel
const _rowPadding = 8.0;
const _maxRows = 4; // rows of text one line may take
const _quietScale = 0.9; // lines not spoken, against the one that is
const _underScale = 0.76; // a translation, against the line it is under
const _underGap = 3.0;
// With the weight axis: the theme's styles carry one of their own, which won over the weight in variable
// fonts, and some letters then came out broken.
const _bold = TextStyle(
    fontWeight: FontWeight.w600, fontVariations: [FontVariation('wght', 600)]);
const _medium = TextStyle(
    fontWeight: FontWeight.w500, fontVariations: [FontVariation('wght', 500)]);
const _stagger = 0.032; // seconds each following line leaves after the one before it
const _mostStagger = 9; // lines further on leave together

class LyricsView extends StatefulWidget {
  const LyricsView({
    super.key,
    required this.texts,
    required this.starts,
    required this.active,
    required this.near,
    required this.size,
    required this.accent,
    required this.color,
    required this.chip,
    required this.onChip,
    required this.onPlayFrom,
    this.unders = const [],
    this.blur = false,
    this.backLabel = '',
  });

  final List<String> texts;
  final List<String> unders; // a translation under each line, '' for none
  final List<int> starts; // milliseconds
  final int active; // the line spoken, -1 between lines
  final int near; // the last line begun: the list stays on it
  final double size;
  final bool blur;
  final Color accent;
  final Color color;
  final Color chip;
  final Color onChip;
  final String backLabel; // "{}" is the time gone back to
  final void Function(int line) onPlayFrom;

  @override
  State<LyricsView> createState() => LyricsViewState();
}

/// A position pulled to its target, a touch less than critically damped.
class _Spring {
  _Spring(this.position, this.velocity) : target = position;

  static const _stiffness = 105.0;
  static final _damping = 2 * 0.84 * math.sqrt(_stiffness);

  double position;
  double velocity;
  double target;
  double? _next; // the target to take at [_due]
  double _due = 0;

  void aim(double to, double now, double delay) {
    if (delay <= 0) {
      target = to;
      _next = null;
      return;
    }
    // Still waiting for an earlier line: leave at that time, for the new place.
    _due = _next == null ? now + delay : math.min(_due, now + delay);
    _next = to;
  }

  void step(double now, double seconds) {
    final next = _next;
    if (next != null && now >= _due) {
      target = next;
      _next = null;
    }
    final steps = math.max(1, (seconds * 240).ceil());
    final dt = seconds / steps;
    for (var i = 0; i < steps; i++) {
      velocity += (_stiffness * (target - position) - _damping * velocity) * dt;
      position += velocity * dt;
    }
  }

  /// The same way, from and to somewhere else.
  void shift(double by) {
    position += by;
    target += by;
    if (_next case final next?) _next = next + by;
  }

  bool get settled =>
      _next == null && (target - position).abs() < 0.3 && velocity.abs() < 4;
}

/// Stops the list with the hand that moved it, in the middle of a line.
class _LineSnap extends ScrollPhysics {
  const _LineSnap(this.view, {super.parent});

  final LyricsViewState view;

  @override
  _LineSnap applyTo(ScrollPhysics? ancestor) =>
      _LineSnap(view, parent: buildParent(ancestor));

  static final _spring = SpringDescription.withDampingRatio(
      mass: 1, stiffness: _brake * _brake, ratio: 1);

  @override
  double carriedMomentum(double existingVelocity) =>
      0; // flicks one after another do not add up

  @override
  Simulation? createBallisticSimulation(
      ScrollMetrics position, double velocity) {
    if (!view._snaps) {
      return super.createBallisticSimulation(position, velocity);
    }
    final from = position.pixels;
    final to = view._center(view._stop(from, velocity));
    final tolerance = toleranceFor(position);
    final way = to - from;
    if (way.abs() < tolerance.distance) return null;
    // As much of its speed as the way takes: it never runs past the line and back.
    final speed = velocity.sign == way.sign
        ? math.min(velocity.abs(), _brake * way.abs()) * way.sign
        : 0.0;
    return ScrollSpringSimulation(_spring, from, to, speed,
        tolerance: tolerance);
  }
}

class _Frame extends ChangeNotifier {
  void drawn() => notifyListeners();
}

class LyricsViewState extends State<LyricsView>
    with SingleTickerProviderStateMixin {
  ScrollController? _scroll;
  late final Ticker _ticker = createTicker(_tick);
  final _frame = _Frame();
  int _line = 0; // in the middle while browsing

  // The words drawn: the widget's, but for those that came while the list was browsed.
  List<String> _texts = const [];
  List<String> _unders = const [];

  // Layout, worked out once per width.
  List<double> _heights = const [];
  List<double> _tops = const [0];
  Object? _measured;
  double _height = 0;
  double _side = _gutter; // left and right of the lines

  // Following.
  _Spring? _lead; // the list itself
  final Map<int, _Spring> _rows = {}; // lines that left later than the list
  final Map<int, double> _slack = {}; // what they still lagged when a hand took the list
  double _now = 0; // the ticker's clock, seconds
  Duration? _last;
  bool _driving = false; // the scroll reports now are the list's own
  int _target = 0;
  int? _asked; // the line asked for, until the track is there
  Timer? _patience;

  // Browsing.
  bool _browsing = false;
  int _hands = 0; // fingers and mouse buttons down on the list
  bool _byHand = false; // moved by a hand last, not by the wheel
  Timer? _rest;
  int? _before; // the line spoken before a jump, while the way back is offered
  Timer? _undo;

  double get offset =>
      _scroll?.hasClients == true ? _scroll!.offset : -1;

  bool get browsing => _browsing;

  bool get _snaps => _browsing && _byHand && _heights.isNotEmpty;

  // A line asked for counts as spoken at once.
  int get _spoken => _asked ?? widget.near;
  int get _lit => _asked ?? widget.active;

  /// How far line [index] is drawn from its place in the list.
  double lag(int index) {
    final row = _rows[index];
    if (row != null) return offset - row.position;
    return _slack[index] ?? 0;
  }

  @override
  void initState() {
    super.initState();
    _target = math.max(0, widget.near);
    _take();
  }

  @override
  void didUpdateWidget(LyricsView old) {
    super.didUpdateWidget(old);
    if (!listEquals(old.starts, widget.starts)) {
      _forget();
      _browsing = false;
      _rest?.cancel();
      _dropUndo();
      _target = math.max(0, widget.near);
      _measured = null;
      _take();
      return;
    }
    if (!_browsing && _hands == 0) _take(); // else once the list is let go of
    if (old.near != widget.near) _reported();
  }

  void _take() {
    _texts = widget.texts;
    _unders = widget.unders;
  }

  /// The words that came while a hand was on the list.
  void _catchUp() {
    if (!identical(_texts, widget.texts) || !identical(_unders, widget.unders)) {
      setState(_take);
    }
  }

  String _under(int index) => index < _unders.length ? _unders[index] : '';

  @override
  void dispose() {
    _rest?.cancel();
    _undo?.cancel();
    _patience?.cancel();
    _ticker.dispose();
    _scroll?.dispose();
    _frame.dispose();
    super.dispose();
  }

  // ── layout ────────────────────────────────────────────────────────────────

  TextStyle _style(BuildContext context) => DefaultTextStyle.of(context)
      .style
      .merge(_bold.copyWith(fontSize: widget.size, height: 1.45));

  TextStyle _underStyle(TextStyle style) => style
      .merge(_medium.copyWith(fontSize: widget.size * _underScale, height: 1.4));

  /// Every line's height at this width, so any line's place is known without building it.
  bool _measure(BuildContext context, double width, double height) {
    final style = _style(context);
    final scaler = MediaQuery.textScalerOf(context);
    final key = (_texts, _unders, width, height, style, scaler);
    if (key == _measured) return false;
    final before = _measured;
    _measured = key;
    _height = height;
    _side = math.max(_gutter, (width - _widest) / 2 + _gutter);
    var texts = const <String>[], unders = const <String>[], heights = const <double>[];
    if (before
            case (
              List<String> a,
              List<String> b,
              double wide,
              double _,
              TextStyle drawn,
              TextScaler scaled
            )
        when a.length == _texts.length &&
            wide == width &&
            drawn == style &&
            scaled == scaler) {
      if (identical(a, _texts) && identical(b, _unders)) {
        return true; // only the height: the lines are as they were
      }
      texts = a; // other words: lines without a change keep their height
      unders = b;
      heights = _heights;
    }
    final place = heights.isEmpty ? 0.0 : _center(_target);
    final painter = TextPainter(
        textAlign: TextAlign.center,
        textDirection: Directionality.of(context),
        textScaler: scaler,
        maxLines: _maxRows,
        ellipsis: '…');
    final room = math.max(80.0, width - 2 * _side - 2 * _rowPadding);
    double tall(String text, TextStyle style) {
      painter.text = TextSpan(text: text, style: style);
      painter.layout(maxWidth: room);
      return painter.height.ceilToDouble();
    }

    final small = _underStyle(style);
    _heights = [
      for (var i = 0; i < _texts.length; i++)
        if (heights.isNotEmpty &&
            texts[i] == _texts[i] &&
            (i < unders.length ? unders[i] : '') == _under(i))
          heights[i]
        else
          tall(_texts[i], style) +
              (_under(i).isEmpty ? 0 : _underGap + tall(_under(i), small)) +
              2 * _rowPadding
    ];
    _tops = [0];
    for (final height in _heights) {
      _tops.add(_tops.last + height);
    }
    painter.dispose();
    if (heights.isEmpty) return true;
    _shift(_center(_target) - place);
    return false;
  }

  /// The lines above the one spoken take more or less room than before: everything moves along, unseen.
  void _shift(double by) {
    if (by == 0 || _scroll?.hasClients != true) return;
    _scroll!.position.correctBy(by); // (the list is laid out next, at its new place)
    _lead?.shift(by);
    for (final row in _rows.values) {
      row.shift(by);
    }
  }

  /// The offset that puts [line] in the middle (the list is padded by half its height).
  double _center(int line) {
    if (_heights.isEmpty) return 0;
    final index = line.clamp(0, _heights.length - 1);
    return _tops[index] + _heights[index] / 2;
  }

  /// The line in the middle at an offset.
  int _at(double pixels) {
    var low = 0, high = _heights.length - 1;
    while (low < high) {
      final middle = (low + high + 1) ~/ 2;
      if (_tops[middle] <= pixels) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    return low;
  }

  /// The line a list let go of at [pixels] stops on: the one there, or the next the way it was going.
  int _stop(double pixels, double velocity) {
    final carry = (velocity * _carryFor).clamp(-_mostCarry, _mostCarry);
    final line = _at(pixels + carry);
    if (velocity.abs() < _flick || (_center(line) - pixels) * velocity >= 0) {
      return line;
    }
    return (line + velocity.sign.toInt()).clamp(0, _heights.length - 1);
  }

  // ── following the track ───────────────────────────────────────────────────

  void _reported() {
    final near = math.max(0, widget.near);
    if (_asked != null) {
      if (near != _asked) return; // from before the seek
      _forget();
    }
    _target = near;
    _follow();
  }

  void _forget() {
    _patience?.cancel();
    _patience = null;
    _asked = null;
  }

  void _follow() {
    final scroll = _scroll;
    if (_browsing || _hands > 0 || scroll == null || !scroll.hasClients) return;
    final to = _center(_target), from = scroll.offset;
    if (MediaQuery.disableAnimationsOf(context)) {
      _jump(to);
      return;
    }
    if (_lead == null && (to - from).abs() < 0.3) return;
    final lead = _lead ??= _Spring(from, 0);
    if (!_ticker.isActive) {
      _last = null;
      _ticker.start();
    }
    _slack.clear();
    lead.aim(to, _now, 0);
    final way = to - from;
    if (way.abs() > _height) {
      _rows.clear(); // a jump elsewhere: everything together
      return;
    }
    // Every line on the screen now or at the end.
    final first = _at(math.min(from, to) - _height / 2);
    final last = _at(math.max(from, to) + _height / 2);
    _rows.removeWhere((index, _) => index < first || index > last);
    for (var index = first; index <= last; index++) {
      final after = way >= 0 ? index - _target + 1 : _target + 1 - index;
      final delay = after.clamp(0, _mostStagger) * _stagger;
      if (delay <= 0 && !_rows.containsKey(index)) continue; // moves with the list
      (_rows[index] ??= _Spring(from, lead.velocity)).aim(to, _now, delay);
    }
  }

  void _tick(Duration elapsed) {
    final last = _last;
    _last = elapsed;
    final seconds = last == null
        ? 1 / 120
        : math.min(0.05, (elapsed - last).inMicroseconds / 1e6);
    _now += seconds;
    final lead = _lead;
    if (lead != null) {
      lead.step(_now, seconds);
      for (final row in _rows.values) {
        row.step(_now, seconds);
      }
      final done = lead.settled && _rows.values.every((row) => row.settled);
      if (done) {
        lead.position = lead.target;
        _rows.clear();
        _lead = null;
      }
      _move(lead.position);
    }
    if (_slack.isNotEmpty) {
      final left = math.exp(-seconds / 0.07);
      _slack.updateAll((_, value) => value * left);
      _slack.removeWhere((_, value) => value.abs() < 0.3);
    }
    _frame.drawn();
    if (_lead == null && _slack.isEmpty) _ticker.stop();
  }

  void _move(double to) {
    final scroll = _scroll;
    if (scroll == null || !scroll.hasClients) return;
    final position = scroll.position;
    _driving = true;
    try {
      scroll.jumpTo(
          to.clamp(position.minScrollExtent, position.maxScrollExtent));
    } finally {
      _driving = false;
    }
  }

  void _jump(double to) {
    _lead = null;
    _rows.clear();
    _slack.clear();
    _move(to);
    _frame.drawn();
  }

  /// A hand is on the list: it stops where it is, and lines still on their way close up.
  void _yield() {
    if (_lead == null) return;
    for (final index in _rows.keys) {
      _slack[index] = lag(index);
    }
    _rows.clear();
    _lead = null;
  }

  // ── browsing ──────────────────────────────────────────────────────────────

  void _down() {
    _hands++;
    _byHand = true;
    _rest?.cancel();
    _yield();
  }

  void _up() {
    _hands = math.max(0, _hands - 1);
    if (_hands > 0) return;
    if (_browsing) {
      _wait();
    } else {
      _catchUp();
      _follow(); // only a touch: on with what it interrupted
    }
  }

  void _signal(PointerSignalEvent event) {
    if (event is PointerScrollEvent) _byHand = false;
  }

  bool _scrolled(ScrollNotification report) {
    if (_driving || report.depth != 0) return false;
    final byHand = report is UserScrollNotification
        ? report.direction != ScrollDirection.idle
        : report is ScrollUpdateNotification && _hands > 0;
    final line = _at(report.metrics.pixels);
    if (byHand && !_browsing) {
      _yield();
      _dropUndo();
      setState(() {
        _browsing = true;
        _line = line;
      });
    }
    if (_browsing) {
      if (line != _line) {
        if (_hands > 0) HapticFeedback.selectionClick();
        setState(() => _line = line);
      }
      _wait();
    }
    return false;
  }

  /// Starts again with every move: it ends once the list has been still for a moment.
  void _wait() {
    _rest?.cancel();
    if (_hands == 0) {
      _rest = Timer(_byHand ? restAfterHand : restAfterWheel, _rested);
    }
  }

  void _rested() {
    if (!mounted || !_browsing || _hands > 0) return;
    if (_scroll?.hasClients == true &&
        _scroll!.position.isScrollingNotifier.value) {
      _wait(); // a slow frame, not the end
    } else if (_line == math.max(0, _spoken)) {
      _back(); // hardly moved: the track goes on as it was
    } else {
      _play(_line);
    }
  }

  void _back() {
    _rest?.cancel();
    if (_browsing) setState(() => _browsing = false);
    _catchUp();
    _follow();
  }

  void _dropUndo() {
    _undo?.cancel();
    _before = null;
  }

  void _play(int line, {bool undo = true}) {
    _patience?.cancel();
    final from = _spoken;
    _dropUndo();
    setState(() {
      if (undo && from >= 0 && (line - from).abs() >= undoLines) {
        _before = from;
        _undo = Timer(undoFor, () => setState(_dropUndo));
      }
      _asked = _target = line;
    });
    _patience = Timer(seekPatience, () {
      setState(_forget);
      _target = math.max(0, widget.near);
      _follow();
    });
    widget.onPlayFrom(line);
    _back();
  }

  // ── drawing ───────────────────────────────────────────────────────────────

  Widget _row(BuildContext context, int index, TextStyle style) {
    final near = _spoken;
    final away = (index - math.max(0, near)).abs();
    final spoken = near >= 0 && away == 0;
    final large = _browsing ? index == _line : spoken;
    final double opacity;
    if (large) {
      opacity = 1;
    } else if (_browsing) {
      opacity = 0.55;
    } else {
      opacity = math.max(0.3, 0.68 - 0.09 * math.max(0, away - 1));
    }
    final sigma = widget.blur && !_browsing && !spoken
        ? math.min(1.8, 0.4 * math.max(0, away - 1))
        : 0.0;
    // Under a hand the line in the middle answers at once.
    final time = Duration(milliseconds: _browsing ? 140 : 420);
    const curve = Curves.easeOutCubic;
    final color = index == _lit ? widget.accent : widget.color;
    Widget words(String text, TextStyle style) => AnimatedDefaultTextStyle(
          duration: time,
          curve: curve,
          style: style,
          textAlign: TextAlign.center,
          maxLines: _maxRows,
          overflow: TextOverflow.ellipsis,
          child: Text(text),
        );
    Widget text = words(_texts[index], style.copyWith(color: color));
    if (_under(index) case final under when under.isNotEmpty) {
      text = Column(mainAxisSize: MainAxisSize.min, spacing: _underGap, children: [
        text,
        words(under,
            _underStyle(style).copyWith(color: color.withValues(alpha: 0.82))),
      ]);
    }
    if (widget.blur) {
      text = TweenAnimationBuilder<double>(
        tween: Tween(end: sigma),
        duration: time,
        curve: curve,
        builder: (_, value, child) => ImageFiltered(
          enabled: value > 0.05,
          imageFilter: ui.ImageFilter.blur(
              sigmaX: value, sigmaY: value, tileMode: TileMode.decal),
          child: child,
        ),
        child: text,
      );
    }
    return AnimatedBuilder(
      animation: _frame,
      builder: (_, child) =>
          Transform.translate(offset: Offset(0, lag(index)), child: child),
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: () => _play(index),
          child: AnimatedOpacity(
            opacity: opacity,
            duration: time,
            curve: curve,
            child: AnimatedScale(
              scale: large ? 1 : _quietScale,
              duration: time,
              curve: curve,
              child: Padding(
                padding: const EdgeInsets.all(_rowPadding),
                child: Center(child: text),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _list(BuildContext context) {
    final style = _style(context);
    return Listener(
      onPointerDown: (_) => _down(),
      onPointerUp: (_) => _up(),
      onPointerCancel: (_) => _up(),
      onPointerPanZoomStart: (_) => _down(),
      onPointerPanZoomEnd: (_) => _up(),
      onPointerSignal: _signal,
      child: NotificationListener<ScrollNotification>(
        onNotification: _scrolled,
        child: ScrollConfiguration(
          behavior: ScrollConfiguration.of(context).copyWith(
            dragDevices: PointerDeviceKind.values.toSet(),
            overscroll: false,
            scrollbars: false,
            physics: const BouncingScrollPhysics(
                parent: AlwaysScrollableScrollPhysics()),
          ),
          child: ListView.builder(
            controller: _scroll,
            physics: _LineSnap(this),
            padding: EdgeInsets.symmetric(
                horizontal: _side, vertical: _height / 2),
            itemCount: _heights.length,
            itemExtentBuilder: (index, _) =>
                index < _heights.length ? _heights[index] : null,
            itemBuilder: (context, index) => _row(context, index, style),
          ),
        ),
      ),
    );
  }

  static String clock(int milliseconds) {
    final total = math.max(0, milliseconds ~/ 1000);
    String two(int value) => value.toString().padLeft(2, '0');
    final hours = total ~/ 3600, minutes = total ~/ 60 % 60;
    return hours > 0
        ? '$hours:${two(minutes)}:${two(total % 60)}'
        : '$minutes:${two(total % 60)}';
  }

  /// Beside the line in the middle while browsing: a pointer and when it is spoken.
  Widget _pointer() {
    final edge = _side - _gutter;
    return Stack(children: [
      Positioned(
        left: edge,
        width: _gutter,
        top: _height / 2 - 12,
        height: 24,
        child: Icon(Icons.play_arrow_rounded, size: 24, color: widget.accent),
      ),
      Positioned(
        right: edge,
        width: _gutter,
        top: _height / 2 - 12,
        height: 24,
        child: Center(
          child: FittedBox(
            fit: BoxFit.scaleDown,
            child: Text(
              clock(widget.starts[_line.clamp(0, widget.starts.length - 1)]),
              style: _bold.copyWith(
                  color: widget.accent,
                  fontSize: 12,
                  fontFeatures: const [FontFeature.tabularFigures()]),
            ),
          ),
        ),
      ),
    ]);
  }

  /// Back to where the track was before a jump.
  Widget _wayBack(int line) => Positioned(
        left: 0,
        right: 0,
        bottom: 8,
        child: Center(
          child: FilledButton.icon(
            icon: const Icon(Icons.undo_rounded, size: 18),
            label: Text(widget.backLabel
                .replaceFirst('{}', clock(widget.starts[line]))),
            style: FilledButton.styleFrom(
                backgroundColor: widget.chip, foregroundColor: widget.onChip),
            onPressed: () => _play(line, undo: false),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) => LayoutBuilder(
        builder: (context, box) {
          final changed = _measure(context, box.maxWidth, box.maxHeight);
          if (_heights.isEmpty) return const SizedBox.shrink();
          if (_scroll == null) {
            _scroll = ScrollController(initialScrollOffset: _center(_target));
          } else if (changed) {
            // Another width or other lines: the place is another too.
            WidgetsBinding.instance.addPostFrameCallback((_) {
              if (mounted && !_browsing) _jump(_center(_target));
            });
          }
          return ClipRect(
            child: Stack(fit: StackFit.expand, children: [
              ShaderMask(
                blendMode: BlendMode.dstIn,
                shaderCallback: (bounds) => const LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: [
                    Colors.transparent,
                    Colors.black,
                    Colors.black,
                    Colors.transparent
                  ],
                  stops: [0, 0.14, 0.86, 1],
                ).createShader(bounds),
                child: _list(context),
              ),
              IgnorePointer(
                child: AnimatedOpacity(
                  opacity: _browsing ? 1 : 0,
                  duration: const Duration(milliseconds: 160),
                  child: _pointer(),
                ),
              ),
              if (_before case final line? when !_browsing) _wayBack(line),
            ]),
          );
        },
      );
}
