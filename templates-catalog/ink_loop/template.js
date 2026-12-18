(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-ExtraBold', " + T.sans;
  var yellow = '#FFDD37';

  function mark(x, y, width, height, progress) {
    // Two imperfect sweeps in local coordinates keep the pen width constant.
    var w = width / 2 + 19, h = height * 0.65;
    var path = 'M' + (0.72 * w) + ' ' + (-0.83 * h) +
      ' C' + (-0.14 * w) + ' ' + (-1.38 * h) + ' ' + (-w) + ' ' + (-h) + ' ' + (-w) + ' 2' +
      ' C' + (-w) + ' ' + (1.43 * h) + ' ' + (0.88 * w) + ' ' + (1.22 * h) + ' ' + w + ' 0' +
      ' Q' + (1.12 * w) + ' ' + (-1.27 * h) + ' ' + (-0.4 * w) + ' ' + (-0.92 * h);
    return '<path transform="translate(' + x + ' ' + y + ') rotate(-3)" d="' + path +
      '" stroke="' + yellow + '" stroke-linecap="round" stroke-width="9" fill="none" pathLength="1"' +
      ' stroke-dasharray="1" stroke-dashoffset="' + (1 - progress) + '"/>';
  }

  function draw(f) {
    var svg = '<defs><linearGradient id="fade" x2="0" y2="1">' +
      '<stop stop-opacity="0"/><stop offset=".55" stop-color="#111116" stop-opacity=".78"/>' +
      '<stop offset="1" stop-color="#08090C" stop-opacity=".95"/></linearGradient></defs>' +
      '<rect y="880" width="1080" height="1040" fill="url(#fade)"/>';
    if (f.title.length && f.t < 2.6) {
      var a = K.clamp01((2.6 - f.t) / 0.3);
      var title = f.title.join(' ').toUpperCase();
      var w = Math.min(822, K.measureW(title, 38, 800, bold));
      svg += '<g transform="rotate(-3 530 212)" opacity="' + a + '">' +
        '<path d="M' + (504 - w / 2) + ' 166h' + (w + 60) + 'l-7 78h-' + (w + 58) + 'Z" fill="' + yellow + '"/>' +
        T.line(title, 530, 219, 38, '#151318', 822, bold, 800, 'middle') + '</g>';
    }
    if (!f.main) return svg;
    var lines = T.rows(f.main, 784, 88, bold, 800);
    var size = 88;
    lines.forEach(function (s) {
      size = Math.min(size, Math.floor(784 * 88 / K.measureW(s, 88, 800, bold)));
    });
    // Respect a supplied emphasis before choosing a word from the phrase.
    var words = f.main.split(/\s+/);
    var keyed = f.cue.zh.find(function (part) { return part.hl || part.key; });
    var focus = keyed && (keyed.hl || keyed.s);
    if (!focus || f.main.indexOf(focus) < 0) focus = words[K.pickFocalIndex(words)];
    var pos = f.main.indexOf(focus), cursor = 0, loop = '';
    var p = K.easeOutCubic(f.age / 0.4);
    var lettering = '<g data-track="primary" stroke="#09090E" stroke-width="7" paint-order="stroke" stroke-linejoin="round">';
    lines.forEach(function (s, i) {
      var y = 1430 - (lines.length - i - 1) * 123;
      var width = K.measureW(s, size, 800, bold);
      lettering += T.line(s, 520, y, size, '#FFFFFF', 784, bold, 800, 'middle');
      var start = f.main.indexOf(s, cursor), offset = pos - start;
      cursor = start + s.length;
      if (offset >= 0 && offset < s.length) {
        var before = offset ? K.measureW(s.slice(0, offset), size, 800, bold) : 0;
        var span = K.measureW(s.slice(offset, offset + focus.length), size, 800, bold);
        loop = mark(520 - width / 2 + before + span / 2, y - size * 0.29, span, size, p);
      }
    });
    return svg + loop + lettering + '</g>' +
      T.block(f.source, 'source', 520, 1552, 815, 44, 54, '#FFFAD9', T.sans, 500, 'middle').svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:80, y:132, w:900, h:156}, {slot:'caption', x:82, y:1190, w:882, h:460}];
  };
})();
