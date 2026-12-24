/// A playing playlist put in another order (the audio player's shuffled queue) one entry at a time, which
/// leaves the one that plays alone.
library;

/// [order] names the entries by their present places, in the order wanted.  [move] is media_kit's: the
/// entry at the first place takes the place of the one at the second.
Future<void> arrangePlaylist(
    List<int> order, Future<void> Function(int from, int to) move) async {
  final now = List<int>.generate(order.length, (index) => index);
  for (var to = 0; to < order.length; to++) {
    final from = now.indexOf(order[to]);
    if (from <= to) continue; // in its place already (those before it all are)
    await move(from, to);
    now.insert(to, now.removeAt(from));
  }
}

/// Whether [order] names each of [count] entries once.
bool isArrangement(List<int> order, int count) =>
    order.length == count &&
    order.toSet().length == count &&
    order.every((place) => place >= 0 && place < count);
