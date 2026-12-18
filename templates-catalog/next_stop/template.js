(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-ExtraBold', " + T.sans;
  var yellow = '#FFCB21', ink = '#161E24', white = '#F9F9F1';
  var board = '<defs><pattern id="led" width="13" height="13" patternUnits="userSpaceOnUse">' +
    '<circle cx="6" cy="6" r="2.6" fill="#384047"/></pattern></defs>' +
    '<path d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z" fill="' + ink + '"/>' +
    '<path d="M0 0H1080V107H0ZM0 1794H1080V1920H0Z" fill="url(#led)"/>' +
    '<path d="M0 126H1080V274H0Z" fill="' + yellow + '"/>' +
    '<g transform="translate(92 155)" stroke="' + ink + '" stroke-width="8" fill="none">' +
    '<rect width="76" height="73" rx="14"/><path d="M0 43H76M18 75L5 91M58 75L71 91M14 59H25M51 59H62"/></g>' +
    '<path d="M860 201h105m-40 -42 42 42-42 42" stroke="' + ink + '" stroke-width="16" fill="none"/>';
  function draw(f) {
    var svg = board + T.line(f.kicker.toUpperCase(), 213, 222, 56, ink, 602, bold);
    var lines = f.title.length === 1 ? T.rows(f.title[0], 880, 111, bold) : f.title;
    lines.slice(0, 2).forEach(function (s, i) {
      var p = K.easeOutQuint((f.t - i*.06) / .44);
      svg += T.line(s, 85, (lines.length === 1 ? 509 : 448) + i*131 + 35*(1-p), 124, white, 888, bold);
    });
    if (f.main) {
      var main = T.block(f.main, 'primary', 94, 1393, 846, 66, 79, yellow, T.sans, 700);
      var enter = K.easeOutCubic(f.age / .25);
      svg += '<g opacity="' + (.58 + .42*enter) + '">' + main.svg + '</g>' +
        T.block(f.source, 'source', 95, main.next, 837, 44, 55, white, T.sans, 500).svg;
    }
    // The marker measures elapsed clip time, independent of station names.
    if (f.duration > 0) {
      var x = 107 + 834 * K.clamp01(f.t / f.duration);
      svg += '<path d="M107 1715H941" stroke="#63727A" stroke-width="12"/>' +
        '<path d="M107 1715H' + x + '" stroke="' + yellow + '" stroke-width="12"/>';
      for (var i = 0; i < 7; i++) {
        var cx = 107 + i*139;
        svg += '<circle cy="1715" cx="' + cx + '" r="15" fill="' + ink + '" stroke="' +
          (cx <= x ? yellow : white) + '" stroke-width="7"/>';
      }
      svg += '<circle cx="' + x + '" cy="1715" r="27" fill="' + yellow + '" stroke="' + ink + '" stroke-width="6"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:75, y:126, w:912, h:508}, {slot:'caption', x:85, y:1300, w:878, h:365}];
  };
})();
