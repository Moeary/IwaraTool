import 'dart:math';

import 'package:flutter_test/flutter_test.dart';
import 'package:iwaratool_dart_tests/player_order.dart';

void main() {
  test('every order is reached with moves that only bring entries forward',
      () async {
    final random = Random(7);
    for (final count in [1, 2, 3, 8, 40]) {
      for (var round = 0; round < 20; round++) {
        final entries = List<String>.generate(count, (index) => 'track $index');
        final order = List<int>.generate(count, (index) => index)
          ..shuffle(random);
        final wanted = [for (final place in order) entries[place]];
        await arrangePlaylist(order, (from, to) async {
          // mpv's playlist-move only puts the entry at "to" itself when it comes from behind it.
          expect(from, greaterThan(to));
          entries.insert(to, entries.removeAt(from));
        });
        expect(entries, wanted);
      }
    }
  });

  test('an order that leaves the playlist as it is moves nothing', () async {
    await arrangePlaylist([0, 1, 2], (from, to) async => fail('moved'));
  });

  test('only an order naming each entry once counts', () {
    expect(isArrangement([2, 0, 1], 3), isTrue);
    expect(isArrangement([], 0), isTrue);
    for (final order in [
      [0, 1],
      [0, 1, 1],
      [0, 1, 3],
      [-1, 0, 1],
    ]) {
      expect(isArrangement(order, 3), isFalse, reason: '$order');
    }
  });
}
