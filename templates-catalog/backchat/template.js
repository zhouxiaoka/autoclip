(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-Bold', " + T.sans;
  var names = [];
  var shade = '<defs><linearGradient id="talk" x2="0" y2="1">' +
    '<stop stop-color="#171626" stop-opacity=".77"/><stop offset=".24" stop-opacity="0"/>' +
    '<stop offset=".53" stop-opacity="0"/><stop offset="1" stop-color="#0C0C18" stop-opacity=".89"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#talk)"/>';
  var coral = '#FF977D', mint = '#92F0D6', dark = '#151626';

  function draw(f) {
    var svg = shade;
    if (f.title.length) {
      svg += '<path d="M91 152h71v63h-50l-21 19Z" fill="' + coral + '"/>' +
        '<path d="M137 183h72v81l-21 -18h-51Z" fill="' + mint + '"/>' +
        T.line(f.title.join(' '), 239, 226, 67, '#FFF', 692, bold);
    }
    if (!f.main) return svg;
    var name = f.cue.speaker;
    var side = names.length === 2 ? names.indexOf(name) : -1;
    var fill = side < 0 ? '#FFFDF7' : side === 0 ? coral : mint;
    var main = T.block(f.main, 'primary', 50, 92, 714, 60, 76, dark, bold);
    var sub = T.block(f.source, 'source', 52, main.next + 1, 710, 43, 55, '#303044', T.sans, 500);
    var height = sub.next - 8;
    var slide = 39 * (1 - K.easeOutQuint(f.age / .27));
    var x = side < 0 ? 123 : side === 0 ? 68 - slide : 169 + slide;
    var y = side < 0 ? 1282 + slide * .55 : 1282;
    svg += '<g transform="translate(' + x + ' ' + y + ')">';
    if (name) {
      var left = side !== 1;
      svg += '<g stroke="#11111F" stroke-width="6" paint-order="stroke">' +
        T.line(name, left ? 16 : 790, -26, 42, '#FFF', 757, bold, 700, left ? 'start' : 'end') + '</g>';
    }
    svg += '<rect width="812" height="' + height + '" rx="52" fill="' + fill + '"/>';
    if (side >= 0) {
      svg += '<path transform="translate(' + (side ? 812 : 0) + ' ' + height + ') scale(' +
        (side ? -1 : 1) + ' 1)" d="M0 -71Q4 -19 -21 0Q28 0 55 -31Z" fill="' + fill + '"/>';
    }
    return svg + main.svg + sub.svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (data) {
    // Rebuild on a new clip. Seeking must never change who is on each side.
    names = Array.from(new Set(window.ACTemplate.moments(data).map(function (cue) {
      return cue.speaker;
    }).filter(Boolean)));
    renderer.setData(data);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:86, y:139, w:880, h:134}, {slot:'caption', x:42, y:1190, w:974, h:461}];
  };
})();
