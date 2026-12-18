(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var roman = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var ink = '#19211E', red = '#D53D23', rice = '#FBF6E9';
  // Successive washes have different edge frequencies. Keep them stable on seeks.
  function ridge(y, phase, color, opacity) {
    var d = 'M0 0H1080V' + y;
    for (var x = 1080; x >= 0; x -= 4) {
      var height = y + 59*Math.sin(x/241 + phase) + 22*Math.sin(x/56 + phase) +
        10*Math.cos(x/18 + phase) + 5*Math.sin(x*4.5);
      d += 'L' + x + ' ' + Math.round(height);
    }
    return '<path d="' + d + 'Z" fill="' + color + '" opacity="' + opacity + '"/>';
  }
  var wash = '<defs><linearGradient id="ink" x2="0" y2="1">' +
    '<stop offset=".5" stop-color="#091513" stop-opacity="0"/>' +
    '<stop offset=".73" stop-color="#071512" stop-opacity=".85"/>' +
    '<stop offset="1" stop-color="#071512"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#ink)"/>' +
    ridge(448, .3, rice, .35) + ridge(414, 1, rice, .48) + ridge(359, .2, rice, 1);
  function draw(f) {
    var p = K.easeOutCubic(f.t/.94);
    var svg = wash + '<circle cx="842" cy="' + (253 + 58*(1-p)) + '" r="105" fill="' + red + '"/>' +
      '<path d="M650 328Q820 318 1015 326L813 332L932 337L752 342Z" fill="' + rice + '"/>' +
      T.line(f.title.join(' '), 86, 284, 162, ink, 621, italic, 400) +
      T.line(f.kicker, 97, 139, 33, ink, 566, T.sans, 500);
    if (f.main) {
      var brush = K.easeOutCubic(f.age/.43);
      var main = T.block(f.main, 'primary', 117, 1402, 818, 83, 96, rice, roman, 400);
      svg += '<path transform="translate(88 1324) scale(1 ' + brush + ')" fill="' + red +
        '" d="M0 0L11 4L6 135L3 111L1 163Z"/>' +
        '<g opacity="' + (.72+.28*brush) + '">' + main.svg + '</g>' +
        T.block(f.source, 'source', 120, main.next-8, 815, 45, 55, '#EBDEBD', T.sans, 500).svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:55, y:90, w:938, h:409}, {slot:'caption', x:83, y:1305, w:873, h:391}];
  };
})();
