(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var roman = "'InstrumentSerif-Regular', 'Songti SC', 'SimSun', serif";
  var italic = "'InstrumentSerif-Italic', 'Songti SC', 'SimSun', serif";
  var gold = '#FFD38E', ivory = '#FFF8E9';
  function draw(f) {
    var svg = '<defs><linearGradient id="dusk" x2="0%" y2="100%">' +
      '<stop stop-color="#190F12" stop-opacity="0"/><stop offset=".64" stop-color="#140C10" stop-opacity=".74"/>' +
      '<stop offset="1" stop-color="#0F090C" stop-opacity=".94"/></linearGradient>' +
      '<filter id="shade"><feDropShadow dy="4" stdDeviation="7" flood-opacity=".64"/></filter></defs>' +
      '<rect y="640" width="1080" height="1280" fill="url(#dusk)"/>';
    // The closing title is timed to the edit, independently of the final cue.
    var start = f.duration ? Math.max(0, f.duration - 3.8) : 0;
    var age = f.t - start;
    if (f.title.length && age >= 0) {
      var first = K.easeOutCubic(age / 0.65);
      var second = K.easeOutCubic((age - 0.19) / 0.75);
      // CJK glyphs fill more of the em square than Instrument Serif.
      var cjk = /[\u3040-\u9fff]/.test(f.title.join(''));
      var y = f.title.length > 1 ? (cjk ? 952 : 977) : 1106;
      svg += '<rect width="1080" height="1920" fill="#210E09" opacity="' + 0.19 * first + '"/>' +
        '<g text-anchor="middle" filter="url(#shade)">' +
        '<g opacity="' + first + '" transform="translate(0 ' + 36 * (1 - first) + ')">' +
        T.line(f.title[0], 540, y, cjk ? 132 : 154, ivory, 850, roman, 400, 'middle') + '</g>' +
        '<g opacity="' + second + '" transform="translate(0 ' + 38 * (1 - second) + ')">' +
        T.line(f.title[1], 540, cjk ? 1120 : 1138, cjk ? 148 : 187, gold, 838, italic, 400, 'middle') + '</g></g>';
      var reach = 158 * second;
      svg += '<g transform="translate(540 1210)" opacity="' + second + '">' +
        '<path d="M-36 0h-' + reach + ' M36 0h' + reach + '" stroke="' + gold + '" stroke-width="2"/>' +
        '<path d="M0 -24Q2 -2 19 0Q2 2 0 24Q-2 2 -19 0Q-2 -2 0 -24Z" fill="' + gold + '"/></g>';
      if (f.cue && f.cue.speaker) {
        svg += '<g opacity="' + K.easeOutCubic((age - 0.5) / 0.55) + '">' +
          T.line(f.cue.speaker, 540, 1291, 36, gold, 770, T.sans, 500, 'middle') + '</g>';
      }
    }
    if (f.main) {
      var main = T.block(f.main, 'primary', 534, 1420, 846, 57, 70, ivory, T.sans, 600, 'middle');
      var sub = T.block(f.source, 'source', 534, main.next - 8, 838, 42, 54, '#F3DEC0', T.sans, 400, 'middle');
      var enter = K.easeOutCubic(f.age / 0.25);
      svg += '<g filter="url(#shade)" opacity="' + (0.42 + 0.58 * enter) + '" transform="translate(0 ' +
        11 * (1 - enter) + ')">' + main.svg + sub.svg + '</g>';
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:90, y:790, w:900, h:518}, {slot:'caption', x:96, y:1350, w:870, h:298}];
  };
})();
