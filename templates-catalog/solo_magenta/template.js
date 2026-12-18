(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var display = "'BarlowCondensed-BlackItalic', " + T.sans;
  var body = "'Poppins-ExtraBold', " + T.sans, pink = '#FF168D';
  var shade = '<defs><linearGradient id="fade" x2="0" y2="1">' +
    '<stop stop-color="#170321" stop-opacity="0"/><stop offset="1" stop-color="#13061D" stop-opacity=".94"/>' +
    '</linearGradient></defs><rect y="827" width="1080" height="1093" fill="url(#fade)"/>';
  function draw(f) {
    var svg = shade, title = f.title.join(' ').toUpperCase();
    if (title && f.t < .54) {
      var zoom = .94 + .06*K.easeOutCubic(f.t/.2) + .68*K.easeOutCubic((f.t-.26)/.28);
      svg += '<defs><mask id="window"><rect width="1080" height="1920" fill="white"/>' +
        '<g transform="translate(540 890) rotate(-10) scale(' + zoom + ')">' +
        T.line(title, 0, 125, 432, 'black', 946, display, 900, 'middle') + '</g></mask></defs>' +
        '<rect width="1080" height="1920" fill="#EC006E" mask="url(#window)" opacity="' +
        (.93*K.clamp01((.54-f.t)/.26)) + '"/>';
    }
    if (title) {
      var p = K.easeOutQuint((f.t-.27)/.45);
      svg += '<g transform="translate(' + (-1140*(1-p)) + ' 0) rotate(-7 540 285)">' +
        '<path fill="#170321" d="M114 189L1043 186L951 432L51 419Z"/>' +
        '<path fill="' + pink + '" d="M125 167L1033 173L940 396L39 406Z"/>' +
        T.line(title, 532, 352, 219, 'white', 803, display, 900, 'middle') +
        '<path fill="#FFEB74" d="M912 122l17 -72l12 71l65 -14l-50 42l41 55l-69 -30l-35 55l7 -67l-60 -13Z"/></g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 521, 1409, 831, 76, 91, '#FFFFFF', body, 800, 'middle');
      var sub = caption(f.source, 'source', 521, main.next-3, 840, 48, 59, '#FFF2D5', T.sans, 600, 'middle');
      var q = K.easeOutQuint(f.age/.37);
      svg += '<g transform="translate(521 1409) scale(' + (.9+.1*q) + ') translate(-521 -1409)" ' +
        'stroke="#210625" stroke-width="13" paint-order="stroke" stroke-linejoin="round">' + main.svg + '</g>' +
        '<g stroke="#210625" stroke-width="7" paint-order="stroke">' + sub.svg + '</g>' +
        '<path transform="translate(521 ' + (sub.next-27) + ') scale(' + q + ' 1)" d="M-201 0L201 -14L152 9L-210 13Z" fill="' + pink + '"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:32, y:55, w:1015, h:454}, {slot:'caption', x:87, y:1290, w:899, h:419}];
  };
})();
