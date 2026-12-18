(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-ExtraBold', " + T.sans;
  var ink = '#231B19', orange = '#FF6A35', label = '#FFE59C';
  var grooves = '';
  for (var i = 108; i <= 364; i += 7) {
    grooves += '<circle r="' + i + '" stroke-opacity="' + (i % 6 ? 0.15 : 0.42) + '"/>';
  }
  function record(t) {
    // The reflection stays put while the printed label turns with the platter.
    return '<g transform="translate(970 248)"><circle r="388" fill="#171418"/>' +
      '<g fill="none" stroke="#FCE2BC" stroke-width="2">' + grooves + '</g>' +
      '<path fill="url(#shine)" d="M-370 -91A381 381 0 0 1 -223 -309L223 309A381 381 0 0 1 370 91Z"/>' +
      '<g transform="rotate(' + (t * 52 % 360) + ')"><circle r="101" fill="' + label + '"/>' +
      '<path d="M-100 0A100 100 0 0 1 100 0Z" fill="' + orange + '"/>' +
      '<circle r="85" fill="none" stroke="#201716" stroke-width="2"/><circle r="15" fill="#171418"/>' +
      '<path d="M-33 47H33M-21 57H21" stroke="#171418" stroke-width="5"/></g></g>';
  }
  function clock(t) {
    return Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0');
  }
  function draw(f) {
    var svg = '<defs><linearGradient id="shine" x2=".55" y2="1">' +
      '<stop stop-color="#FFF" stop-opacity=".26"/><stop offset=".54" stop-opacity="0"/>' +
      '<stop offset="1" stop-color="#FFF" stop-opacity=".22"/></linearGradient></defs>' +
      '<path fill="' + orange + '" d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z"/>' + record(f.t);
    var lines = f.title.length === 1 ? T.rows(f.title[0], 475, 138, bold) : f.title;
    svg += T.line(f.kicker.toUpperCase(), 78, 182, 33, ink, 455, bold);
    lines.slice(0, 2).forEach(function (s, i) {
      svg += T.line(s, 71, (lines.length > 1 ? 367 : 427) + 141 * i, 145, ink, 489, bold);
    });
    if (f.main) {
      var p = K.easeOutCubic(f.age / .21);
      var main = T.block(f.main, 'primary', 89, 1404, 854, 64, 77, ink, bold);
      svg += '<g transform="translate(' + (p - 1) * 21 + ' 0)">' + main.svg + '</g>' +
        T.block(f.source, 'source', 92, main.next, 850, 43, 54, '#432119', T.sans, 500).svg;
    }
    if (f.duration > 0) {
      var x = 102 + 862 * K.clamp01(f.t / f.duration);
      svg += '<path d="M102 1668H964" stroke="#AA4022" stroke-width="5"/>' +
        '<path d="M102 1668H' + x + '" stroke="' + ink + '" stroke-width="7"/>' +
        '<circle cx="' + x + '" cy="1668" r="15" fill="' + ink + '"/>' +
        T.line(clock(f.t), 94, 1736, 34, ink, 165, bold) +
        T.line(clock(f.duration), 966, 1736, 34, ink, 165, bold, 700, 'end');
    }
    if (f.cue && f.cue.speaker) svg += T.line(f.cue.speaker, 530, 1736, 34, ink, 480, bold, 700, 'middle');
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:64, y:130, w:515, h:405}, {slot:'caption', x:84, y:1310, w:881, h:336}];
  };
})();
