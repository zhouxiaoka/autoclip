/* Time-based SVG compositions for portrait exports. Only the text helpers
 * accept user content. Geometry, colours and transform strings are local. */
(function (global) {
  'use strict';
  const T = global.ACType, K = global.ACSvgKit;
  const path = (d, fill, stroke = 'none', width = 1) =>
    '<path d="' + d + '" fill="' + fill + '" stroke="' + stroke + '" stroke-width="' + width + '"/>';
  const line = (d, color, width = 2) => path(d, 'none', color, width);
  const group = (transform, child, opacity = 1) =>
    '<g transform="' + transform + '" opacity="' + opacity + '">' + child + '</g>';
  const rect = (x, y, w, h, fill, r = 0) =>
    '<rect x="' + x + '" y="' + y + '" width="' + w + '" height="' + h + '" rx="' + r + '" fill="' + fill + '"/>';
  const dot = (x, y, r, fill, stroke = 'none', width = 1) =>
    '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + fill + '" stroke="' + stroke + '" stroke-width="' + width + '"/>';
  const repeat = (count, draw) => Array.from({length:count}, (_, i) => draw(i)).join('');
  function gradient(id, a, b, start = 1, end = 1) {
    return '<defs><linearGradient id="' + id + '" x2="0" y2="1"><stop stop-color="' + a +
      '" stop-opacity="' + start + '"/><stop offset="1" stop-color="' + b + '" stop-opacity="' + end + '"/></linearGradient></defs>';
  }
  function wash(color, amount = .95) {
    return gradient('top', color, color, amount, 0) + rect(0,0,1080,600,'url(#top)') +
      gradient('foot', color, color, 0, amount) + rect(0,1010,1080,510,'url(#foot)') +
      group('',rect(0,1520,1080,400,color),amount);
  }
  const bands = (top, bottom = top) => rect(0,0,1080,657,top) + rect(0,1263,1080,657,bottom);
  const sans = T.sans;
  const face = "'Display', " + sans;
  function mount(draw, wide) {
    const renderer = T.create(f => {
      const intro = K.easeOutCubic(f.t / .82), beat = K.easeOutQuint(f.age / .38);
      const progress = K.clamp01(f.t / Math.max(.1, f.duration || 1));
      const title = (x, y, size, color, width = 850, anchor = 'middle', caps = false) => {
        const value = f.title.join(' ');
        return group('translate(0 ' + 22*(1-intro) + ')',
          T.line(caps ? value.toUpperCase() : value, x, y, size, color, width, face, 400, anchor));
      };
      const kicker = (x, y, color, width = 740, anchor = 'middle') =>
        T.line(f.kicker, x, y, 32, color, width, sans, 600, anchor);
      function captions({x = 522, y = 1410, width = 816, size = 75, align = 'middle',
        ink = '#fff', sub = '#fff', font = face, dx = 0, dy = 14, subSize = 44} = {}) {
        if (!f.main) return '';
        const block = global.ACWordBlock;
        const main = block(f.main, 'primary', x, y, width, size, size + 13, ink,
          font, font === face ? 400 : 700, align);
        const source = block(f.source, 'source', x, main.next - 4, width, subSize, subSize + 12, sub, sans, 500, align);
        const motion = 'translate(' + dx * (1-beat) + ' ' + dy * (1-beat) + ')';
        return group(motion, main.svg + source.svg);
      }
      return draw({f, intro, beat, progress, title, kicker, captions});
    });
    renderer.occupiedRects = () => [
      {slot:'hook', x:55, y:74, w:963, h:wide ? 582 : 398},
      {slot:'caption', x:76, y:1264, w:901, h:442}
    ];
    return renderer;
  }
  global.ACComposition = {mount, path, line, group, rect, dot, repeat, gradient, wash, bands, sans};
})(window);
