// The picture behind the audio player's page. Run with: pixi run test-dart (needs Flutter).
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:iwaratool_dart_tests/backdrop_view.dart';

/// The left half in one color, the right half in another.
Future<ui.Image> halves(int width, int height,
    [Color left = Colors.black, Color right = Colors.white]) {
  final recorder = ui.PictureRecorder();
  final canvas = Canvas(recorder);
  final half = width / 2;
  canvas.drawRect(Rect.fromLTWH(0, 0, half, height.toDouble()), Paint()..color = left);
  canvas.drawRect(Rect.fromLTWH(half, 0, half, height.toDouble()), Paint()..color = right);
  return recorder.endRecording().toImage(width, height);
}

class Given extends ImageProvider<Given> {
  Given(this.image);

  final ui.Image image;

  @override
  Future<Given> obtainKey(ImageConfiguration configuration) => SynchronousFuture(this);

  @override
  ImageStreamCompleter loadImage(Given key, ImageDecoderCallback decode) =>
      OneFrameImageStreamCompleter(SynchronousFuture(ImageInfo(image: image.clone())));
}

class Broken extends ImageProvider<Broken> {
  @override
  Future<Broken> obtainKey(ImageConfiguration configuration) => SynchronousFuture(this);

  @override
  ImageStreamCompleter loadImage(Broken key, ImageDecoderCallback decode) =>
      OneFrameImageStreamCompleter(Future.error('no picture'));
}

/// The red of each pixel along the middle row.
Future<List<int>> row(ui.Image image) async {
  final ByteData data = (await image.toByteData())!;
  final y = image.height ~/ 2;
  return [for (var x = 0; x < image.width; x++) data.getUint8((y * image.width + x) * 4)];
}

void main() {
  final key = GlobalKey<BackdropViewState>();
  BackdropViewState view() => key.currentState!;

  var unreadable = 0;

  Future<void> show(WidgetTester tester, ImageProvider? picture, {double blur = 0}) async {
    await tester.pumpWidget(MaterialApp(
        home: SizedBox(width: 400, height: 800, child: BackdropView(
            key: key, picture: picture, blur: blur, onUnreadable: () => unreadable++))));
    // Decoding and drawing off the screen happen outside the test's clock.
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 60)));
    await tester.pump();
  }

  testWidgets('a blur keeps the picture whole, softens its edges inside and not at the rim', (tester) async {
    await tester.runAsync(() async {
      final picture = await halves(800, 600);
      final sharp = await blurred(picture, 0);
      expect([sharp.width, sharp.height], [800, 600]);
      var before = 0;
      for (final blur in [10.0, 35.0, 70.0, 100.0]) {
        final made = await blurred(picture, blur);
        expect(made.width / made.height, closeTo(800 / 600, 0.03));
        final reds = await row(made);
        expect(reds.first, lessThan(12), reason: 'blur $blur: nothing mixes in at the left rim');
        expect(reds.last, greaterThan(243), reason: 'blur $blur: nor at the right');
        // The way from dark to light gets wider with the blur, whatever size it is drawn at.
        final part = 1000 * reds.where((red) => red > 25 && red < 230).length ~/ reds.length;
        expect(part, greaterThan(before));
        before = part;
        made.dispose();
      }
      final strongest = await blurred(picture, 100);
      expect(strongest.height, lessThan(100)); // cheap to keep and to draw
    });
  });

  testWidgets('it tells how dark and how bright a picture is', (tester) async {
    await tester.runAsync(() async {
      expect(await tones(await halves(800, 600)), [0, 255]);
      expect(await tones(await halves(3000, 20, Colors.white, Colors.white)), [255, 255]);
      expect(await tones(await halves(60, 90, const Color(0xFF404040), const Color(0x00FFFFFF))), [64, 64]);
      expect(await tones(await halves(60, 90, Colors.transparent, Colors.transparent)), [128, 128]);
    });
    final told = <List<int>>[];
    final picture = Given((await tester.runAsync(() => halves(80, 60)))!);
    for (final blur in [10.0, 50.0]) {
      await tester.pumpWidget(MaterialApp(
          home: BackdropView(picture: picture, blur: blur, onTones: told.add)));
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 60)));
    }
    expect(told, [[0, 255]]); // once for each picture, whatever the blur
  });

  testWidgets('steps are finer at the weak end', (tester) async {
    expect(spreadOf(0), 0);
    expect(spreadOf(10) - spreadOf(0), lessThan(spreadOf(100) - spreadOf(90)));
    expect(spreadOf(140), spreadOf(100));
  });

  testWidgets('another picture fades in over the last one', (tester) async {
    final first = (await tester.runAsync(() => halves(400, 300)))!;
    final second = (await tester.runAsync(() => halves(300, 400, Colors.red, Colors.blue)))!;
    await show(tester, Given(first));
    expect(find.byType(RawImage), findsOneWidget);
    await tester.pumpAndSettle();
    await show(tester, Given(second));
    expect(find.byType(RawImage), findsNWidgets(2)); // the one before under it: the page never blinks
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.byType(RawImage), findsNWidgets(2));
    await tester.pumpAndSettle();
    expect(find.byType(RawImage), findsOneWidget);
    expect([view().drawn!.width, view().drawn!.height], [300, 400]);
  });

  testWidgets('another blur takes its place at once, and the last one asked for counts', (tester) async {
    final picture = Given((await tester.runAsync(() => halves(800, 600)))!);
    await show(tester, picture);
    await tester.pumpAndSettle();
    expect(view().drawn!.height, 600);
    for (final blur in [20.0, 40.0, 60.0]) {
      await tester.pumpWidget(MaterialApp(
          home: SizedBox(width: 400, height: 800, child: BackdropView(key: key, picture: picture, blur: blur))));
    }
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 80)));
    await tester.pump();
    expect(find.byType(RawImage), findsOneWidget);
    final wanted = (await tester.runAsync(() => blurred(picture.image, 60)))!;
    expect(view().drawn!.height, wanted.height);
    await show(tester, picture);
    expect(view().drawn!.height, 600); // and back to the sharp one
  });

  testWidgets('no picture, or one that cannot be read, leaves the page plain', (tester) async {
    await show(tester, null, blur: 30);
    expect(find.byType(RawImage), findsNothing);
    expect(unreadable, 0);
    await show(tester, Broken(), blur: 30);
    expect(find.byType(RawImage), findsNothing);
    expect(unreadable, 1);
    expect(tester.takeException(), isNull);
    await show(tester, Given((await tester.runAsync(() => halves(40, 30)))!), blur: 30);
    expect(find.byType(RawImage), findsOneWidget);
    await show(tester, null, blur: 30);
    expect(find.byType(RawImage), findsNothing);
  });
}
