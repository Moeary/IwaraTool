// The picture behind the audio player's page, blurred once.
//
// A blur over the page (BackdropFilter, ImageFiltered) is worked out again with every frame drawn, and the
// subtitles in front of this picture move for hours. Here the picture is drawn blurred off the screen, as
// small as the blur allows (it leaves no detail to keep), and the page draws that one image from then on.
// Another picture fades in over the last; another blur takes its place as soon as it is ready.
//
// It also tells how dark and how bright a picture is: Python dims it by that, so that text stays readable.
//
// Python gives the picture and the blur (``app/ui/components/backdrop_view.py``). ``flet_build.py`` copies
// this file into every packaged client.
import 'dart:async';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flet/flet.dart';
import 'package:material_ui/material_ui.dart';

class BackdropExtension extends FletExtension {
  @override
  Widget? createWidget(Key? key, Control control) =>
      control.type == 'BackdropView'
          ? BackdropControl(key: key, control: control)
          : null;
}

class BackdropControl extends StatefulWidget {
  const BackdropControl({super.key, required this.control});

  final Control control;

  @override
  State<BackdropControl> createState() => _BackdropControlState();
}

class _BackdropControlState extends State<BackdropControl> {
  final _view = GlobalKey<BackdropViewState>();
  Object? _src;
  ImageProvider? _picture;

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
    if (name != 'get_drawn') throw Exception('Unknown BackdropView method: $name');
    final drawn = _view.currentState?.drawn; // the packaged build's self-check
    return drawn == null ? [0, 0] : [drawn.width, drawn.height];
  }

  @override
  Widget build(BuildContext context) {
    final src = widget.control.get('src');
    if (src != _src) {
      _src = src;
      _picture = src == null || src == '' ? null : parseImageProvider(src, context);
    }
    return LayoutControl(
      control: widget.control,
      child: BackdropView(
        key: _view,
        picture: _picture,
        blur: widget.control.getDouble('blur', 0)!,
        onTones: (tones) => widget.control.triggerEvent('tones', tones),
        onUnreadable: () =>
            widget.control.triggerEvent('unreadable', src is String ? src : ''),
      ),
    );
  }
}

const _fade = Duration(milliseconds: 420);

/// The strongest blur (100), as a part of the picture's shorter side.
const _strongest = 0.07;

/// Blurred, the picture keeps this many pixels for each step of the blur: fewer would show.
const _detail = 5.0;
const _smallest = 48.0; // pixels of its shorter side at least
const _largest = 1080.0; // and at most: a light blur hides the rest

/// Behind text a picture is never needed larger than the screen.
const _leastSide = 1280.0;
const _mostSide = 3840.0;

/// How far a blur spreads, in parts of the picture's shorter side; finer steps at the weak end.
double spreadOf(double blur) =>
    _strongest * math.pow(blur.clamp(0, 100) / 100, 1.6).toDouble();

class BackdropView extends StatefulWidget {
  const BackdropView(
      {super.key,
      required this.picture,
      this.blur = 0,
      this.onTones,
      this.onUnreadable});

  final ImageProvider? picture;

  /// 0 (sharp) to 100.
  final double blur;

  /// The [tones] of another picture, before it shows.
  final ValueChanged<List<int>>? onTones;

  /// [picture] could not be decoded: the last one stays.
  final VoidCallback? onUnreadable;

  @override
  State<BackdropView> createState() => BackdropViewState();
}

class BackdropViewState extends State<BackdropView>
    with SingleTickerProviderStateMixin {
  late final AnimationController _in =
      AnimationController(vsync: this, duration: _fade)
        ..addStatusListener(_faded);

  ImageStream? _stream;
  late final ImageStreamListener _listener =
      ImageStreamListener(_decoded, onError: _failed);

  ImageInfo? _picture; // as decoded
  ui.Image? _shown; // what the page draws
  ui.Image? _before; // the picture before, while this one fades in over it
  bool _arrives = false; // [_picture] has not been drawn yet
  bool _drawing = false;
  double? _drawnBlur;

  /// What is on the page now.
  ui.Image? get drawn => _shown;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_stream == null) _resolve();
  }

  @override
  void didUpdateWidget(BackdropView old) {
    super.didUpdateWidget(old);
    if (widget.picture != old.picture) {
      _resolve();
    } else if (widget.blur != old.blur) {
      _draw();
    }
  }

  @override
  void dispose() {
    _stream?.removeListener(_listener);
    _in.dispose();
    _picture?.dispose();
    _shown?.dispose();
    _before?.dispose();
    super.dispose();
  }

  void _resolve() {
    final picture = widget.picture;
    _stream?.removeListener(_listener);
    _stream = null;
    if (picture == null) {
      setState(_clear);
      return;
    }
    final screen = View.of(context).physicalSize.longestSide;
    final side = screen.clamp(_leastSide, _mostSide).round();
    _stream = ResizeImage(picture,
            width: side, height: side, policy: ResizeImagePolicy.fit)
        .resolve(createLocalImageConfiguration(context))
      ..addListener(_listener);
  }

  void _clear() {
    _in.stop();
    _picture?.dispose();
    _shown?.dispose();
    _before?.dispose();
    _picture = null;
    _shown = _before = null;
    _drawnBlur = null;
  }

  void _decoded(ImageInfo info, bool _) {
    if (!mounted) {
      info.dispose();
      return;
    }
    _stream?.removeListener(_listener); // the first frame of a GIF is enough
    _picture?.dispose();
    _picture = info;
    _arrives = true;
    _measure(info);
    _draw();
  }

  Future<void> _measure(ImageInfo info) async {
    if (widget.onTones == null) return;
    final picture = info.image.clone();
    final List<int> found;
    try {
      found = await tones(picture);
    } finally {
      picture.dispose();
    }
    if (mounted && identical(info, _picture)) widget.onTones?.call(found);
  }

  void _failed(Object error, StackTrace? _) {
    debugPrint('BackdropView: the picture could not be read: $error');
    if (mounted) widget.onUnreadable?.call();
  }

  /// Draws the picture with the blur asked for, once more when either changed meanwhile.
  Future<void> _draw() async {
    if (_drawing) return;
    _drawing = true;
    try {
      while (mounted &&
          _picture != null &&
          (_arrives || _drawnBlur != widget.blur)) {
        final source = _picture!.image.clone(), blur = widget.blur;
        final another = _arrives;
        _arrives = false;
        final ui.Image made;
        try {
          made = await blurred(source, blur);
        } finally {
          source.dispose();
        }
        if (!mounted || _picture == null) {
          made.dispose();
          return;
        }
        if (_arrives) {
          made.dispose(); // yet another picture came
          continue;
        }
        setState(() {
          _drawnBlur = blur;
          if (another) {
            _before?.dispose();
            _before = _shown;
            _in.forward(from: 0);
          } else {
            _shown?.dispose();
          }
          _shown = made;
        });
      }
    } finally {
      _drawing = false;
    }
  }

  void _faded(AnimationStatus status) {
    if (status != AnimationStatus.completed || _before == null) return;
    setState(() {
      _before!.dispose();
      _before = null;
    });
  }

  Widget _filling(ui.Image image, [Animation<double>? opacity]) => RawImage(
        image: image,
        fit: BoxFit.cover,
        width: double.infinity,
        height: double.infinity,
        opacity: opacity,
        filterQuality: FilterQuality.medium,
      );

  @override
  Widget build(BuildContext context) {
    final shown = _shown, before = _before;
    return ExcludeSemantics(
      child: IgnorePointer(
        child: RepaintBoundary(
          child: Stack(fit: StackFit.expand, children: [
            if (before != null) _filling(before),
            if (shown != null) _filling(shown, _in),
          ]),
        ),
      ),
    );
  }
}

/// How dark and how bright [picture] is, 0–255: a seventh of it lies beyond each. Where it is transparent the
/// page shows through, which needs nothing.
Future<List<int>> tones(ui.Image picture) async {
  const side = 32;
  final recorder = ui.PictureRecorder();
  Canvas(recorder).drawImageRect(
      picture,
      Rect.fromLTWH(
          0, 0, picture.width.toDouble(), picture.height.toDouble()),
      const Rect.fromLTWH(0, 0, side * 1.0, side * 1.0),
      Paint()..filterQuality = FilterQuality.medium);
  final drawing = recorder.endRecording();
  final small = await drawing.toImage(side, side);
  drawing.dispose();
  final data =
      await small.toByteData(format: ui.ImageByteFormat.rawStraightRgba);
  small.dispose();
  final light = <int>[
    if (data != null)
      for (var at = 0; at < data.lengthInBytes; at += 4)
        if (data.getUint8(at + 3) > 127)
          (data.getUint8(at) * 299 +
                  data.getUint8(at + 1) * 587 +
                  data.getUint8(at + 2) * 114) ~/
              1000
  ]..sort();
  if (light.length < side) return [128, 128];
  return [light[light.length ~/ 7], light[light.length * 6 ~/ 7]];
}

/// [picture] with a blur of 0–100, as small as that blur allows.
Future<ui.Image> blurred(ui.Image picture, double blur) async {
  final spread = spreadOf(blur);
  if (spread <= 0) return picture.clone();
  final shorter = math.min(picture.width, picture.height).toDouble();
  final wanted = (_detail / spread).clamp(_smallest, _largest);
  final scale = math.min(1.0, wanted / shorter);
  final width = math.max(1, (picture.width * scale).round());
  final height = math.max(1, (picture.height * scale).round());
  final sigma = math.max(0.4, spread * shorter * scale);
  // The edges of the picture lie outside what is kept: a blur mixes them with nothing.
  final area = Rect.fromLTWH(0, 0, width.toDouble(), height.toDouble());
  final around = area.inflate(sigma * 2);
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder, area);
  canvas.saveLayer(
      around,
      Paint()
        ..imageFilter = ui.ImageFilter.blur(
            sigmaX: sigma, sigmaY: sigma, tileMode: TileMode.clamp));
  canvas.drawImageRect(
      picture,
      Rect.fromLTWH(
          0, 0, picture.width.toDouble(), picture.height.toDouble()),
      around,
      Paint()..filterQuality = FilterQuality.medium);
  canvas.restore();
  final drawing = recorder.endRecording();
  try {
    return await drawing.toImage(width, height);
  } finally {
    drawing.dispose();
  }
}
