(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-Bold', " + T.sans;
  var violet = '#C8B3FF', white = '#F7F5FF', markers = [];
  var base = '<defs><radialGradient id="glow" cx=".85" cy=".07" r=".85">' +
    '<stop stop-color="#41256C"/><stop offset=".6" stop-color="#141223"/><stop offset="1" stop-color="#0B0A11"/>' +
    '</radialGradient></defs><path fill="url(#glow)" d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z"/>';
  var rings = '';
  for (var i = 0; i < 13; i++) {
    rings += '<ellipse rx="124" ry="68" transform="translate(0 ' + (6 * i - 36) +
      ')" stroke-width="' + (i === 12 ? 4 : 2) + '" stroke-opacity="' + (0.25 + i * .06) + '"/>';
  }

  // Only labelled cues can switch sides. Look up the last marker on each
  // render so that seeking backwards never inherits the next cue's label.
  function draw(f) {
    var active = null;
    for (var i = markers.length - 1; i >= 0; i--) {
      if (markers[i].start <= f.t) { active = markers[i]; break; }
    }
    var p = active ? K.easeOutQuint((f.t - active.start) / .36) : 0;
    var side = active && active.side === 'B' ? 1 : 0;
    var pos = active ? active.from + (side - active.from) * p : 0;
    var svg = base + '<g transform="translate(842 325) rotate(' + (-31 + 66 * pos) + ')" fill="none" stroke="' +
      violet + '">' + rings + '</g>';
    var title = f.title.length === 1 ? T.rows(f.title[0], 593, 101, bold) : f.title;
    svg += T.line(f.kicker.toUpperCase(), 100, 175, 30, violet, 582);
    title.slice(0, 2).forEach(function (line, j) {
      var y = title.length > 1 ? 310 + j * 111 : 369;
      svg += T.line(line, 94, y, 101, white, 587, bold);
    });
    if (active) {
      svg += '<rect x="98" y="503" width="868" height="100" rx="50" fill="#211F30" stroke="#49435F" stroke-width="3"/>' +
        '<rect x="' + (106 + 426 * pos) + '" y="511" width="426" height="84" rx="42" fill="' + violet + '"/>' +
        T.line('A', 319, 572, 51, pos < .5 ? '#130D21' : white, 120, bold, 700, 'middle') +
        T.line('B', 745, 572, 51, pos < .5 ? white : '#130D21', 120, bold, 700, 'middle');
    }
    if (f.main) {
      var text = active && active.start === f.cue.t0 ? f.main.slice(active.prefix) : f.main;
      var main = T.block(text, 'primary', 124, 1410, 814, 60, 78, white, bold);
      var sub = T.block(f.source, 'source', 125, main.next - 6, 810, 42, 54, violet, T.sans, 500);
      var h = Math.max(54, sub.next - 1426);
      svg += '<rect x="85" y="1350" width="9" height="' + h + '" rx="4" fill="' + violet + '"/>' +
        main.svg + sub.svg;
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = function (fill) {
    markers = [];
    window.ACTemplate.moments(fill).forEach(function (cue) {
      var text = K.cueText(cue, fill.audience_language);
      var label = /^([AB])\s*[:：]\s*(?=\S)/;
      var primary = text.match(label);
      var m = primary || window.ACTemplate.sourceText(fill, cue).match(label);
      if (!m) return;
      markers.push({start: cue.t0, side: m[1], prefix: primary ? primary[0].length : 0});
    });
    markers.sort(function (a, b) { return a.start - b.start; });
    markers.forEach(function (mark, j) {
      mark.from = markers[Math.max(j - 1, 0)].side === 'B' ? 1 : 0;
    });
    renderer.setData(fill);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:87, y:120, w:911, h:487}, {slot:'caption', x:80, y:1320, w:875, h:356}];
  };
})();
