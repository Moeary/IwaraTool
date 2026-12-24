import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:iwaratool_dart_tests/client_errors.dart';

void main() {
  testWidgets('a widget that cannot be built is reported and says so', (tester) async {
    final onError = FlutterError.onError; // the test's own, which would fail the test
    final builder = ErrorWidget.builder;
    final earlier = <String>[];
    final heard = <String>[];
    clientErrors.addListener(() => heard.add(clientErrors.error!));
    FlutterError.onError = (details) => earlier.add(details.exceptionAsString());
    try {
      watchClientErrors();
      // What the play history was on phones: a control that takes the rest of a row, in one that wraps.
      await tester.pumpWidget(const Directionality(
        textDirection: TextDirection.ltr,
        child: Wrap(children: [Expanded(child: Text('search'))]),
      ));
    } finally {
      FlutterError.onError = onError;
      ErrorWidget.builder = builder;
    }
    expect(heard, isNotEmpty);
    expect(heard.first, contains('ParentData'));
    expect(earlier, heard); // whoever listened before still does
  });

  testWidgets('the block in its place names the error', (tester) async {
    final onError = FlutterError.onError;
    final builder = ErrorWidget.builder;
    FlutterError.onError = (_) {};
    try {
      watchClientErrors();
      await tester.pumpWidget(Builder(builder: (_) => throw StateError('made-up')));
    } finally {
      FlutterError.onError = onError;
      ErrorWidget.builder = builder;
    }
    final block = tester.widget<ErrorWidget>(find.byType(ErrorWidget));
    expect(block.message, 'This part could not be shown\nBad state: made-up');
  });
}
