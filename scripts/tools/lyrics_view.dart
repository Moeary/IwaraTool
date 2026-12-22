// The audio player's subtitle panel, drawn and moved entirely on the client.
//
// Flet's own lists can only be told to scroll somewhere from Python, one round trip per step, and a
// mouse cannot drag them. Here a finger, mouse, trackpad and wheel all move the list directly and a
// flick runs on. While the track is followed, a new line starts a spring to the middle: the line
// itself leads, those after it leave a little later each, so the lines glide in one after another.
//
// Python gives the lines and which one is spoken (``app/ui/components/lyrics_view.py``) and hears
// which line to play from. ``flet_build.py`` copies this file into every packaged client.
import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flet/flet.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/scheduler.dart';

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
      _starts = [for (final line in lines) (line[0] as num).toInt()];
    }
    final scheme = Theme.of(context).colorScheme;
    return LayoutControl(
      control: control,
      child: LyricsView(
        key: _view,
        texts: _texts,
        starts: _starts,
        active: control.getInt('active', -1)!,
        near: control.getInt('near', -1)!,
        duration: control.getInt('duration', 0)!,
        size: control.getDouble('text_size', 16)!,
        blur: control.getBool('blur', false)!,
        accent: control.getColor('accent', context, scheme.primary)!,
        color: control.getColor('color', context, scheme.onSurfaceVariant)!,
        chip: control.getColor('chip_color', context, scheme.primaryContainer)!,
        onChip:
            control.getColor('on_chip_color', context, scheme.onPrimaryContainer)!,
        playLabel: control.getString('play_label', '')!,
        backLabel: control.getString('back_label', '')!,
        onPlayFrom: (line) => control.triggerEvent('play_from', line),
      ),
    );
  }
}

/// How long after the last move the list goes back to the line spoken.
const resumeAfter = Duration(seconds: 4);

/// How long a line asked for may take to be spoken before the track's own report counts again.
const seekPatience = Duration(milliseconds: 2500);

const _gutter = 44.0; // each side: the guide's button and the end of its line
const _rowPadding = 8.0;
const _maxRows = 4; // rows of text one line may take
const _quietScale = 0.9; // lines not spoken, against the one that is
const _stagger = 0.032; // seconds each following line leaves after the one before it
const _mostStagger = 9; // lines further on leave together

class LyricsView extends StatefulWidget {
  const LyricsView({
    super.key,
    required this.texts,
    required this.starts,
    required this.active,
    required this.near,
    required this.duration,
    required this.size,
    required this.accent,
    required this.color,
    required this.chip,
    required this.onChip,
    required this.onPlayFrom,
    this.blur = false,
    this.playLabel = '',
    this.backLabel = '',
  });

  final List<String> texts;
  final List<int> starts; // milliseconds
  final int active; // the line spoken, -1 between lines
  final int near; // the last line begun: the list stays on it
  final int duration; // of the track, milliseconds
  final double size;
  final bool blur;
  final Color accent;
  final Color color;
  final Color chip;
  final Color onChip;
  final String playLabel;
  final String backLabel;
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

  bool get settled =>
      _next == null && (target - position).abs() < 0.3 && velocity.abs() < 4;
}

class _Frame extends ChangeNotifier {
  void drawn() => notifyListeners();
}

class LyricsViewState extends State<LyricsView>
    with SingleTickerProviderStateMixin {
  ScrollController? _scroll;
  late final Ticker _ticker = createTicker(_tick);
  final _frame = _Frame();
  final _line = ValueNotifier<int>(0); // under the guide while browsing

  // Layout, worked out once per width.
  List<double> _heights = const [];
  List<double> _tops = const [0];
  Object? _measured;
  double _height = 0;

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
  Timer? _resume;

  double get offset =>
      _scroll?.hasClients == true ? _scroll!.offset : -1;

  bool get browsing => _browsing;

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
  }

  @override
  void didUpdateWidget(LyricsView old) {
    super.didUpdateWidget(old);
    if (!identical(old.texts, widget.texts)) {
      _forget();
      _browsing = false;
      _resume?.cancel();
      _target = math.max(0, widget.near);
    } else if (old.near != widget.near) {
      _reported();
    }
  }

  @override
  void dispose() {
    _resume?.cancel();
    _patience?.cancel();
    _ticker.dispose();
    _scroll?.dispose();
    _frame.dispose();
    _line.dispose();
    super.dispose();
  }

  // ── layout ────────────────────────────────────────────────────────────────

  TextStyle _style(BuildContext context) => DefaultTextStyle.of(context)
      .style
      .merge(TextStyle(
          fontSize: widget.size, height: 1.45, fontWeight: FontWeight.w700));

  /// Every line's height at this width, so any line's place is known without building it.
  bool _measure(BuildContext context, double width, double height) {
    final style = _style(context);
    final scaler = MediaQuery.textScalerOf(context);
    final key = (widget.texts, width, height, style, scaler);
    if (key == _measured) return false;
    final before = _measured;
    _measured = key;
    _height = height;
    if (before is (List<String>, double, double, TextStyle, TextScaler) &&
        identical(before.$1, widget.texts) &&
        before.$2 == width &&
        before.$4 == style &&
        before.$5 == scaler) {
      return true; // only the height: the lines are as they were
    }
    final painter = TextPainter(
        textAlign: TextAlign.center,
        textDirection: Directionality.of(context),
        textScaler: scaler,
        maxLines: _maxRows,
        ellipsis: '…');
    final room = math.max(80.0, width - 2 * _gutter - 2 * _rowPadding);
    _heights = [];
    _tops = [0];
    for (final text in widget.texts) {
      painter.text = TextSpan(text: text, style: style);
      painter.layout(maxWidth: room);
      _heights.add(painter.height.ceilToDouble() + 2 * _rowPadding);
      _tops.add(_tops.last + _heights.last);
    }
    painter.dispose();
    return true;
  }

  /// The offset that puts [line] in the middle (the list is padded by half its height).
  double _center(int line) {
    if (_heights.isEmpty) return 0;
    final index = line.clamp(0, _heights.length - 1);
    return _tops[index] + _heights[index] / 2;
  }

  /// The line in the middle at an offset.
  int _under(double pixels) {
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
    final first = _under(math.min(from, to) - _height / 2);
    final last = _under(math.max(from, to) + _height / 2);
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
    _yield();
  }

  void _up() {
    _hands = math.max(0, _hands - 1);
    if (_hands > 0) return;
    if (_browsing) {
      _wait();
    } else {
      _follow(); // only a touch: on with what it interrupted
    }
  }

  bool _scrolled(ScrollNotification report) {
    if (_driving || report.depth != 0) return false;
    final byHand = report is UserScrollNotification
        ? report.direction != ScrollDirection.idle
        : report is ScrollUpdateNotification && _hands > 0;
    if (byHand && !_browsing) {
      _yield();
      setState(() => _browsing = true);
    }
    if (_browsing) {
      _line.value = _under(report.metrics.pixels);
      _wait();
    }
    return false;
  }

  void _wait() {
    _resume?.cancel();
    _resume = Timer(resumeAfter, () => _hands > 0 ? _wait() : _back());
  }

  void _back() {
    _resume?.cancel();
    if (_browsing) setState(() => _browsing = false);
    _follow();
  }

  void _play(int line) {
    _patience?.cancel();
    _asked = _target = line;
    _patience = Timer(seekPatience, () {
      _forget();
      _target = math.max(0, widget.near);
      _follow();
    });
    widget.onPlayFrom(line);
    _back();
  }

  // ── drawing ───────────────────────────────────────────────────────────────

  Widget _row(BuildContext context, int index, TextStyle style) {
    final away = (index - math.max(0, widget.near)).abs();
    final spoken = widget.near >= 0 && away == 0;
    final double opacity;
    if (spoken) {
      opacity = 1;
    } else if (_browsing) {
      opacity = 0.8;
    } else {
      opacity = math.max(0.3, 0.68 - 0.09 * math.max(0, away - 1));
    }
    final sigma = widget.blur && !_browsing && !spoken
        ? math.min(1.8, 0.4 * math.max(0, away - 1))
        : 0.0;
    const time = Duration(milliseconds: 420);
    const curve = Curves.easeOutCubic;
    Widget text = AnimatedDefaultTextStyle(
      duration: time,
      curve: curve,
      style: style.copyWith(
          color: index == widget.active ? widget.accent : widget.color),
      textAlign: TextAlign.center,
      maxLines: _maxRows,
      overflow: TextOverflow.ellipsis,
      child: Text(widget.texts[index]),
    );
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
              scale: spoken ? 1 : _quietScale,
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
      child: NotificationListener<ScrollNotification>(
        onNotification: _scrolled,
        child: ScrollConfiguration(
          behavior: ScrollConfiguration.of(context).copyWith(
            dragDevices: PointerDeviceKind.values.toSet(),
            overscroll: false,
            physics: const BouncingScrollPhysics(
                parent: AlwaysScrollableScrollPhysics()),
          ),
          child: ListView.builder(
            controller: _scroll,
            padding: EdgeInsets.symmetric(
                horizontal: _gutter, vertical: _height / 2),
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

  /// The line across the middle while browsing: its time, how far in, and play from there.
  Widget _guide(BuildContext context, double width) {
    const button = 32.0;
    final rule = Container(height: 1, color: widget.accent.withValues(alpha: 0.35));
    return ValueListenableBuilder<int>(
      valueListenable: _line,
      builder: (context, value, _) {
        final line = value.clamp(0, widget.starts.length - 1);
        final start = widget.starts[line];
        var where = clock(start);
        if (widget.duration > 0) {
          final part = math.min(100, (start * 100 / widget.duration).round());
          where += ' / ${clock(widget.duration)} · $part%';
        }
        final chip = IgnorePointer(
          child: DecoratedBox(
            decoration: BoxDecoration(
                color: widget.chip, borderRadius: BorderRadius.circular(8)),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              child: Text(where,
                  style: TextStyle(
                      color: widget.onChip,
                      fontSize: 12,
                      fontFeatures: const [FontFeature.tabularFigures()])),
            ),
          ),
        );
        // Between the button and the text: the line itself stays readable.
        return Stack(children: [
          Positioned(
            left: 0,
            top: (_height - button) / 2,
            width: button,
            height: button,
            child: IconButton(
              icon: const Icon(Icons.play_arrow_rounded),
              iconSize: 20,
              padding: EdgeInsets.zero,
              tooltip: widget.playLabel.isEmpty ? null : widget.playLabel,
              style: IconButton.styleFrom(
                  backgroundColor: widget.chip,
                  foregroundColor: widget.onChip,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap),
              onPressed: () => _play(line),
            ),
          ),
          Positioned(left: button + 4, width: 24, top: _height / 2, child: rule),
          Positioned(right: 0, width: 28, top: _height / 2, child: rule),
          // On a phone the lines reach the edge: the time goes below them.
          width >= 520
              ? Positioned(right: 4, top: _height / 2 - 30, child: chip)
              : Positioned(left: 4, bottom: 10, child: chip),
          Positioned(
            right: 4,
            bottom: 4,
            height: 32,
            child: FilledButton.tonalIcon(
              icon: const Icon(Icons.graphic_eq_rounded, size: 18),
              label: Text(widget.backLabel),
              onPressed: _back,
            ),
          ),
        ]);
      },
    );
  }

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
                ignoring: !_browsing,
                child: AnimatedOpacity(
                  opacity: _browsing ? 1 : 0,
                  duration: const Duration(milliseconds: 160),
                  child: _guide(context, box.maxWidth),
                ),
              ),
            ]),
          );
        },
      );
}
