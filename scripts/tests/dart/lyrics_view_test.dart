// The subtitle panel under real gestures. Run with: pixi run test-dart (needs Flutter).
import 'package:flutter/gestures.dart';
import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:iwaratool_dart_tests/lyrics_view.dart';

final texts = [for (var i = 0; i < 60; i++) i == 30 ? 'a longer line ' * 8 : 'line $i'];
final starts = [for (var i = 0; i < 60; i++) i * 2000];

void main() {
  final asked = <int>[];
  final panel = GlobalKey<LyricsViewState>();
  LyricsViewState view() => panel.currentState!;

  Future<void> show(WidgetTester tester, int near,
      {double width = 420,
      List<String>? lines,
      List<String> unders = const [],
      List<int>? times,
      ThemeData? theme}) async {
    await tester.pumpWidget(MaterialApp(
      theme: theme,
      home: Center(
        child: SizedBox(
          width: width,
          height: 400,
          child: Material(
            child: LyricsView(
              key: panel,
              texts: lines ?? texts,
              unders: unders,
              starts: times ?? starts,
              active: near,
              near: near,
              size: 16,
              accent: Colors.pink,
              color: Colors.black,
              chip: Colors.white,
              onChip: Colors.black,
              blur: true,
              backLabel: 'back to {}',
              onPlayFrom: asked.add,
            ),
          ),
        ),
      ),
    ));
  }

  setUp(asked.clear);

  /// How far the middle of a line is from the middle of the panel.
  double off(WidgetTester tester, int line) =>
      tester.getCenter(find.text(texts[line])).dy -
      tester.getCenter(find.byType(LyricsView)).dy;

  testWidgets('its lines are as bold in a variable font, whatever the theme says', (tester) async {
    TextStyle style(String text) => tester
        .widget<RichText>(find.descendant(of: find.text(text), matching: find.byType(RichText)))
        .text
        .style!;
    const plain = TextStyle(fontWeight: FontWeight.w400, fontVariations: [FontVariation('wght', 400)]);
    await show(tester, 10, theme: ThemeData(textTheme: const TextTheme(bodyMedium: plain)));
    for (final line in ['line 10', 'line 12']) {
      expect(style(line).fontWeight, FontWeight.w600);
      expect(style(line).fontVariations, [const FontVariation('wght', 600)]);
    }
  });

  testWidgets('starts on the line spoken and springs to the next, later lines later', (tester) async {
    await show(tester, 10);
    expect(off(tester, 10), closeTo(0, 1));
    await show(tester, 11);
    await tester.pump(const Duration(milliseconds: 16));
    var most = 0.0;
    for (var i = 0; i < 8; i++) {
      await tester.pump(const Duration(milliseconds: 16));
      // Lines above go with the list; each one further down is at least as far behind.
      expect(view().lag(9), 0);
      expect(view().lag(14), greaterThanOrEqualTo(view().lag(12)));
      if (view().lag(14) > most) most = view().lag(14);
    }
    expect(most, greaterThan(4));
    await tester.pumpAndSettle();
    expect(off(tester, 11), closeTo(0, 1));
    expect(view().lag(14), 0);
  });

  testWidgets('lines that change faster than the spring settles still end in the middle', (tester) async {
    await show(tester, 5);
    for (var near = 6; near < 14; near++) {
      await show(tester, near);
      await tester.pump(const Duration(milliseconds: 90));
      for (var i = near; i < near + 4; i++) {
        expect(view().lag(i).abs(), lessThan(200));
      }
    }
    await tester.pumpAndSettle();
    expect(off(tester, 13), closeTo(0, 1));
  });

  testWidgets('a far jump and another width land on the line', (tester) async {
    await show(tester, 2);
    await show(tester, 50);
    await tester.pumpAndSettle();
    expect(off(tester, 50), closeTo(0, 1));
    await show(tester, 50, width: 240);
    await tester.pumpAndSettle();
    expect(off(tester, 50), closeTo(0, 1));
    await show(tester, 59);
    await tester.pumpAndSettle();
    expect(off(tester, 59), closeTo(0, 1));
  });

  for (final kind in [PointerDeviceKind.mouse, PointerDeviceKind.touch]) {
    testWidgets('a ${kind.name} drags the list with it and plays from the line it is left on', (tester) async {
      await show(tester, 20);
      final before = view().offset;
      final hand = await tester.startGesture(tester.getCenter(find.byType(LyricsView)), kind: kind);
      await hand.moveBy(const Offset(0, -30));
      await tester.pump();
      final from = view().offset;
      await hand.moveBy(const Offset(0, -130));
      await tester.pump();
      expect(view().offset - from, closeTo(130, 0.1)); // exactly with the hand, in the same frame
      expect(view().browsing, true);
      await show(tester, 21); // the track goes on: the list stays in the hand
      await tester.pump(const Duration(seconds: 6)); // resting is not letting go
      expect(view().browsing, true);
      expect(view().offset - from, closeTo(130, 0.1));
      expect(asked, isEmpty);
      await hand.up();
      await tester.pumpAndSettle();
      await tester.pump(restAfterHand);
      expect(view().browsing, false);
      final line = asked.single;
      expect(line, greaterThan(21));
      expect(before, isNot(view().offset));
      await show(tester, line);
      await tester.pumpAndSettle();
      expect(off(tester, line), closeTo(0, 1));

      asked.clear();
      await tester.fling(find.byType(LyricsView), const Offset(0, -80), 1500, deviceKind: kind);
      expect(asked, isEmpty); // not while it moves
      for (var i = 0; i < 400 && view().browsing; i++) {
        await tester.pump(const Duration(milliseconds: 16));
        if (asked.isEmpty) continue;
        expect(off(tester, asked.single), closeTo(0, 1)); // it came to rest on the line itself
      }
      expect(asked, hasLength(1));
      expect(view().browsing, false);
      await show(tester, asked.single);
      await tester.pump(undoFor);
      await tester.pumpAndSettle();
    });

    for (final speed in [400.0, 1500.0, 4000.0, 12000.0]) {
      for (final up in [true, false]) {
        testWidgets('a ${kind.name} flick of $speed ${up ? 'up' : 'down'} stops with the hand', (tester) async {
          await show(tester, 15);
          final way = up ? 1 : -1;
          await tester.fling(find.byType(LyricsView), Offset(0, -90.0 * way), speed, deviceKind: kind);
          final released = view().offset;
          var last = released;
          await tester.pump();
          for (var i = 0; i < 20; i++) {
            await tester.pump(const Duration(milliseconds: 16));
            expect((view().offset - last) * way, greaterThanOrEqualTo(0)); // slows down, never comes back
            last = view().offset;
          }
          expect((last - released) * way, inInclusiveRange(0, 80)); // two lines at the very most
          expect(asked, isEmpty);
          await tester.pump(const Duration(milliseconds: 16));
          expect(view().offset, last); // still, and on a line
          await tester.pump(restAfterHand);
          expect(off(tester, asked.single), closeTo(0, 0.5));
          expect(view().offset, last);
          await tester.pump(undoFor);
          await tester.pumpAndSettle();
        });
      }
    }
  }

  testWidgets('flicks one after another do not add up', (tester) async {
    await show(tester, 2);
    for (var i = 0; i < 6; i++) {
      await tester.fling(find.byType(LyricsView), const Offset(0, -90), 9000);
      final released = view().offset;
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 70)); // taken hold of again while it still moves
      expect(view().offset - released, inInclusiveRange(0, 80));
    }
    await tester.pumpAndSettle();
    await tester.pump(restAfterHand);
    expect(asked, hasLength(1));
    await tester.pump(undoFor);
    await tester.pumpAndSettle();
  });

  testWidgets('a hand that stopped before it let go leaves the list on its line', (tester) async {
    await show(tester, 10);
    final hand = await tester.startGesture(tester.getCenter(find.byType(LyricsView)));
    for (var i = 0; i < 6; i++) {
      await hand.moveBy(const Offset(0, -45), timeStamp: Duration(milliseconds: 8 * i));
      await tester.pump(const Duration(milliseconds: 8));
    }
    await tester.pump(const Duration(milliseconds: 300));
    final held = view().offset;
    await hand.up(timeStamp: const Duration(milliseconds: 400));
    await tester.pumpAndSettle();
    expect((view().offset - held).abs(), lessThan(22)); // half a line
    await tester.pump(restAfterHand);
    expect(off(tester, asked.single), closeTo(0, 1));
    await tester.pump(undoFor);
    await tester.pumpAndSettle();
  });

  testWidgets('a flick past the last line comes back to it', (tester) async {
    await show(tester, 58);
    await tester.fling(find.byType(LyricsView), const Offset(0, -260), 6000);
    await tester.pumpAndSettle();
    expect(off(tester, 59), closeTo(0, 0.5));
    await tester.pump(restAfterHand);
    expect(asked, [59]);
    await tester.pump(undoFor);
    await tester.pumpAndSettle();
  });

  testWidgets('taking hold in the middle of a glide does not jump', (tester) async {
    await show(tester, 20);
    await show(tester, 21);
    await tester.pump(const Duration(milliseconds: 16));
    await tester.pump(const Duration(milliseconds: 100));
    final offset = view().offset, lag = view().lag(24);
    final hand = await tester.startGesture(tester.getCenter(find.byType(LyricsView)));
    expect(view().lag(24), closeTo(lag, 0.01));
    for (var i = 0; i < 40; i++) {
      await tester.pump(const Duration(milliseconds: 16));
    }
    expect(view().offset, closeTo(offset, 0.01));
    expect(view().lag(24), closeTo(0, 0.5));
    await hand.up(); // only a touch
    await tester.pump(const Duration(milliseconds: 500));
    asked.clear();
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
    expect(off(tester, 21), closeTo(0, 1));
  });

  testWidgets('the wheel browses too', (tester) async {
    await show(tester, 20);
    final from = view().offset;
    final mouse = TestPointer(1, PointerDeviceKind.mouse);
    mouse.hover(tester.getCenter(find.byType(LyricsView)));
    await tester.sendEventToBinding(mouse.scroll(const Offset(0, 120)));
    await tester.pump();
    expect(view().offset - from, closeTo(120, 0.1));
    expect(view().browsing, true);
    await tester.pump(restAfterHand);
    await tester.sendEventToBinding(mouse.scroll(const Offset(0, 120))); // the next notch in time
    await tester.pump(restAfterHand);
    expect(asked, isEmpty);
    await tester.pump(restAfterWheel);
    expect(asked, hasLength(1));
    expect(view().browsing, false);
    await show(tester, asked.single);
    await tester.pump(undoFor);
    await tester.pumpAndSettle();
    expect(off(tester, asked.single), closeTo(0, 1));
  });

  testWidgets('a tap plays from its line and an old report does not pull it back', (tester) async {
    await show(tester, 20);
    await tester.tap(find.text(texts[23]));
    await tester.pump();
    expect(asked, [23]);
    await show(tester, 21); // the track went on before the seek was there
    await tester.pumpAndSettle();
    expect(off(tester, 23), closeTo(0, 1));
    await show(tester, 23);
    await show(tester, 24);
    await tester.pumpAndSettle();
    expect(off(tester, 24), closeTo(0, 1));

    await tester.tap(find.text(texts[22])); // a seek that never happens: back to the track
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
    expect(off(tester, 24), closeTo(0, 1));
  });

  testWidgets('a move that stays on the line changes nothing', (tester) async {
    await show(tester, 30); // several rows tall
    await tester.drag(find.byType(LyricsView), const Offset(0, -25));
    await tester.pump(const Duration(milliseconds: 16));
    await tester.pumpAndSettle();
    await tester.pump(restAfterHand);
    await tester.pumpAndSettle();
    expect(asked, isEmpty);
    expect(view().browsing, false);
    expect(off(tester, 30), closeTo(0, 1));
  });

  testWidgets('taking hold again before it rests waits for the end', (tester) async {
    await show(tester, 20);
    for (var i = 0; i < 3; i++) {
      await tester.drag(find.byType(LyricsView), const Offset(0, -120));
      await tester.pump(const Duration(milliseconds: 100));
      expect(asked, isEmpty);
    }
    await tester.pumpAndSettle();
    await tester.pump(restAfterHand);
    expect(asked, hasLength(1));
    await tester.pump(undoFor);
    await tester.pumpAndSettle();
  });

  testWidgets('the line in the middle names its time, and a jump can be taken back', (tester) async {
    await show(tester, 20);
    final hand = await tester.startGesture(tester.getCenter(find.byType(LyricsView)));
    await hand.moveBy(const Offset(0, -30));
    await hand.moveBy(const Offset(0, -200));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('back to'), findsNothing);
    await hand.up();
    await tester.pumpAndSettle();
    final middle = [for (var i = 15; i < 35; i++) i].firstWhere((i) =>
        find.text(texts[i]).evaluate().isNotEmpty && off(tester, i).abs() < 1);
    expect(find.text(LyricsViewState.clock(starts[middle])), findsOneWidget);
    await tester.pump(restAfterHand);
    final line = asked.single;
    await show(tester, line);
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('back to 0:40'));
    await tester.pump();
    expect(asked, [line, 20]);
    expect(find.textContaining('back to'), findsNothing);
    await show(tester, 20);
    await tester.pumpAndSettle();
    expect(off(tester, 20), closeTo(0, 1));

    await tester.tap(find.text(texts[21])); // the next line: nothing to take back
    await tester.pump();
    expect(find.textContaining('back to'), findsNothing);
    await tester.pump(const Duration(seconds: 3));
    await tester.pumpAndSettle();
  });

  /// How far the middle of a text is from the middle of the panel.
  double from(WidgetTester tester, String text) =>
      tester.getCenter(find.text(text)).dy -
      tester.getCenter(find.byType(LyricsView)).dy;

  testWidgets('a translation stands under its line, in the same row', (tester) async {
    final unders = [for (var i = 0; i < 60; i++) i.isEven ? 'under $i' : ''];
    await show(tester, 20, unders: unders);
    await tester.pumpAndSettle();
    final line = from(tester, 'line 20'), under = from(tester, 'under 20');
    expect(line, lessThan(0));
    expect(under, greaterThan(0));
    expect(line + under, closeTo(0, 6)); // both around the middle
    double size(String text) => tester
        .widget<RichText>(find.descendant(of: find.text(text), matching: find.byType(RichText)))
        .text
        .style!
        .fontSize!;
    expect(size('under 20'), lessThan(size('line 20')));
    await tester.tap(find.text('under 22'));
    await tester.pump();
    expect(asked, [22]);
    await show(tester, 22, unders: unders);
    await tester.pumpAndSettle();
    await show(tester, 23, unders: unders); // one without
    await tester.pumpAndSettle();
    expect(from(tester, 'line 23'), closeTo(0, 1));
  });

  testWidgets('words that arrive leave the list where it is, at rest and in a glide', (tester) async {
    List<String> translated(int until) =>
        [for (var i = 0; i < 60; i++) i < until ? 'translated $i ${'and longer ' * (i % 9)}' : texts[i]];
    await show(tester, 20);
    await show(tester, 20, lines: translated(10)); // lines out of sight, above
    expect(from(tester, 'line 20'), closeTo(0, 0.01)); // in the very same frame
    final all = translated(60);
    await show(tester, 20, lines: all);
    expect(from(tester, all[20]), closeTo(0, 0.01));

    await show(tester, 21, lines: all);
    await tester.pump(const Duration(milliseconds: 16));
    await tester.pump(const Duration(milliseconds: 90));
    final way = from(tester, all[21]);
    expect(way, greaterThan(5));
    await show(tester, 21, lines: all, unders: [for (var i = 0; i < 60; i++) i < 20 ? 'under $i' : '']);
    expect(from(tester, all[21]), closeTo(way, 0.01));
    await tester.pumpAndSettle();
    expect(from(tester, all[21]), closeTo(0, 1));
    expect(asked, isEmpty);
  });

  testWidgets('words that arrive under a hand wait until it lets go', (tester) async {
    final others = [for (var i = 0; i < 60; i++) 'other $i'];
    await show(tester, 20);
    final hand = await tester.startGesture(tester.getCenter(find.byType(LyricsView)));
    await hand.moveBy(const Offset(0, -30));
    await hand.moveBy(const Offset(0, -100));
    await tester.pump();
    final held = view().offset;
    await show(tester, 21, lines: others);
    expect(view().browsing, true);
    expect(view().offset, held);
    expect(find.text('line 22'), findsOneWidget);
    await hand.up();
    await tester.pumpAndSettle();
    await tester.pump(restAfterHand);
    await tester.pump();
    final line = asked.single;
    expect(find.text('line $line'), findsNothing);
    await show(tester, line, lines: others);
    await tester.pumpAndSettle();
    expect(from(tester, 'other $line'), closeTo(0, 1));
    await tester.pump(undoFor);
    await tester.pumpAndSettle();

    asked.clear();
    final finger = await tester.startGesture(tester.getCenter(find.byType(LyricsView)));
    await show(tester, line, lines: texts);
    expect(find.text('other $line'), findsOneWidget);
    await finger.cancel(); // only a touch
    await tester.pumpAndSettle();
    expect(find.text('line $line'), findsOneWidget);
  });

  testWidgets('another track starts on its own line', (tester) async {
    await show(tester, 40);
    await tester.drag(find.byType(LyricsView), const Offset(0, 100));
    await show(tester, 0,
        lines: [for (var i = 0; i < 60; i++) 'other $i'], times: [for (var i = 0; i < 60; i++) i * 3000]);
    await tester.pumpAndSettle();
    expect(view().browsing, false);
    expect(
        tester.getCenter(find.text('other 0')).dy - tester.getCenter(find.byType(LyricsView)).dy,
        closeTo(0, 1));
  });
}
