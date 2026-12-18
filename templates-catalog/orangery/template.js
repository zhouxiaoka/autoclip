(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var leaf = '#163E33', gold = '#EFCE87', ivory = '#FFF9DE';
  var arch = 'M97 1087V560A443 443 0 0 1 983 560V1087Z';
  var frame = '<path d="M0 0H1080V1920H0Z ' + arch + '" fill-rule="evenodd" fill="' + leaf + '"/>' +
    '<g fill="none" stroke="' + gold + '"><path d="' + arch + '" stroke-width="5"/>' +
    '<path d="M73 1087V560A467 467 0 0 1 1007 560V1087M42 1767V50H1038V1767Z" stroke-width="2"/></g>';
  var sprig = '<path d="M0 0Q20 -130 178 -203" fill="none" stroke-width="4" stroke="' + gold + '"/>';
  for (var i = 0; i < 5; i++) {
    var p = (i + 1) / 6;
    sprig += '<g transform="translate(' + (40*p + 138*p*p) + ' ' + (-260*p + 57*p*p) +
      ') rotate(' + (6 + 41*p) + ')"><path fill="' + gold + '" d="M0 0Q-36 -18 -23 -60Q3 -34 0 0Z' +
      'M2 0Q10 -32 42 -32Q30 -5 2 0Z"/></g>';
  }
  function draw(f) {
    var turn = 2 * Math.sin(f.t * 1.8);
    var svg = frame;
    [1, -1].forEach(function (side) {
      svg += '<g transform="translate(' + (side === 1 ? 64 : 1016) +
        ' 285) scale(' + side + ' 1) scale(.91) rotate(' + turn + ')">' + sprig + '</g>';
    });
    svg += '<g transform="translate(540 1087)"><circle r="59" fill="' + leaf + '" stroke="' + gold + '" stroke-width="3"/>';
    for (var n = 0; n < 8; n++) {
      svg += '<ellipse transform="rotate(' + (45*n + 8*turn) + ')" cy="-24" rx="7" ry="18" fill="' + gold + '"/>';
    }
    svg += '</g>' + T.line(f.title.join(' '), 540, 1299, 151, gold, 849, italic, 400, 'middle');
    if (f.main) {
      var enter = K.easeOutCubic(f.age / .28);
      var main = T.block(f.main, 'primary', 536, 1426, 835, 75, 86, ivory, serif, 400, 'middle');
      svg += '<g opacity="' + (0.6 + .4 * enter) + '">' + main.svg + '</g>' +
        T.block(f.source, 'source', 536, main.next, 821, 43, 54, '#EEE2C4', T.sans, 500, 'middle').svg;
    }
    return svg + '<path stroke="' + gold + '" stroke-width="2" d="M335 1711H508M572 1711H745"/>' +
      '<path fill="' + gold + '" d="M540 1693Q544 1707 558 1711Q544 1715 540 1729Q536 1715 522 1711Q536 1707 540 1693Z"/>';
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:94, y:1152, w:890, h:185}, {slot:'caption', x:102, y:1344, w:860, h:344}];
  };
})();
