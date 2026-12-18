(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var condensed = "'Anton-Regular', " + T.sans;
  var paper = '#F3EFDE', ink = '#1D1B25', cobalt = '#3139EB';
  var bars = '';
  // Decorative ticket perforations, not an identifier.
  for (var x = 0; x < 200; x += 20) bars += 'M' + x + ' 0v55M' + (x+7) + ' 0v55';
  var seal = '';
  for (var n = 0; n < 8; n++) {
    seal += '<rect x="-13" y="-134" width="26" height="268" transform="rotate(' + n*180/8 + ')"/>';
  }
  var ticket = '<path fill="' + ink + '" d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z"/>' +
    '<path fill="' + paper + '" d="M54 1264H1026V1625a32 32 0 0 0 0 64V1800H54V1689a32 32 0 0 0 0 -64Z"/>' +
    '<path d="M54 656V135H1026V656Z" fill="' + cobalt + '"/>' +
    '<path d="M110 1657H970" stroke="' + ink + '" stroke-width="3" stroke-dasharray="15 12"/>' +
    '<path transform="translate(747 1699)" d="' + bars + '" stroke="' + ink + '" stroke-width="4"/>' +
    '<path d="M103 216H151M127 192V240" stroke="#FFF" fill="none" stroke-width="9"/>';
  function draw(f) {
    var svg = ticket + T.line(f.kicker.toUpperCase(), 180, 230, 41, paper, 465, T.sans, 700);
    var turn = 28 * K.easeOutCubic(f.t / .65);
    svg += '<g fill="#E0FF67" transform="translate(840 390) rotate(' + turn + ')">' + seal +
      '<circle r="28" fill="' + cobalt + '"/></g>';
    var title = f.title.length === 1 ? T.rows(f.title[0], 560, 147, condensed, 400) : f.title;
    title.slice(0, 2).forEach(function (s, i) {
      var p = K.easeOutQuint((f.t - i*.08) / .46);
      var y = title.length === 1 ? 521 : 434 + i*158;
      svg += T.line(s.toUpperCase(), 106 - 36*(1-p), y, 149, paper, 566, condensed, 400);
    });
    if (f.main) {
      var main = T.block(f.main, 'primary', 119, 1395, 818, 64, 76, ink, T.sans, 700);
      svg += '<g transform="translate(0 ' + 14*(1-K.easeOutCubic(f.age/.24)) + ')">' + main.svg + '</g>' +
        T.block(f.source, 'source', 121, main.next + 6, 818, 44, 54, cobalt, T.sans, 500).svg;
    }
    if (f.cue && f.cue.speaker) {
      svg += T.line(f.cue.speaker.toUpperCase(), 117, 1747, 50, cobalt, 583, condensed, 400);
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:54, y:135, w:972, h:521}, {slot:'caption', x:105, y:1306, w:860, h:348}];
  };
})();
