// Flutter measures a text twice: to draw it, and ahead of that for whatever takes its size from what it holds
// (chips in a row, segmented buttons, dropdowns, menus, tables).  Once the browser has fetched the Chinese or
// Japanese font, only the first measure is taken again (rendering/paragraph.dart, systemFontsDidChange): on a
// first visit those controls stayed too narrow and showed one character of two.
//
// Another text size makes Flutter measure everything again, and a hundredth of a pixel is enough.
// app/server/page.py puts this script into the page.
(() => {
  const root = document.documentElement;
  let timers = [];
  let larger = false;

  const measureAgain = () => {
    larger = !larger;
    root.style.fontSize = larger ? 'calc(100% + 0.01px)' : '';
  };

  new PerformanceObserver((list) => {
    if (!list.getEntries().some((entry) => /\.(woff2?|[ot]tf)(\?|$)/.test(entry.name))) return;
    timers.forEach(clearTimeout);
    timers = [400, 2000].map((delay) => setTimeout(measureAgain, delay)); // the later one for a slow device
  }).observe({ type: 'resource', buffered: true });
})();
