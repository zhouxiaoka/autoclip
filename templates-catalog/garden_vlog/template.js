(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var ink = '#203E35', pop = '#FF7255';
  function draw(f) {
    var svg = '';
    if (f.title.length && f.t < 3.7) {
      var p = K.easeOutCubic(f.t/.85);
      svg += '<g transform="translate(516 316) rotate(-7)" opacity="' + K.clamp01((3.7-f.t)/.48) + '">' +
        '<g style="paint-order:stroke;stroke:#FFFAE7;stroke-width:24;stroke-linejoin:round">' +
        T.line(f.title.join(' '), 0, 0, 154, ink, 690, K.HAND, 700, 'middle') + '</g>' +
        '<path d="M-241 40 Q-96 16 227 48 Q225 53 70 67" pathLength="1" stroke-dasharray="' + p + ' 1" fill="none" stroke="' + pop + '" stroke-linecap="round" stroke-width="13"/>' +
        '<path d="M274 -53Q238 -165 303 -136Q332 -224 371 -177Q395 -135 274 -53Z" fill="' + pop + '" stroke="#FFFCE5" stroke-width="9" transform="rotate(' + (9*Math.sin(5*f.t)) + ' 314 -112)"/></g>';
    }
    if (!f.main) return svg;
    var p0 = K.easeOutQuint(f.age/.36);
    var size = /[\u3400-\u9fff]/.test(f.main) ? 68 : 92;
    var a = caption(f.main, 'primary', 530, 1408, 795, size, 100, ink, K.HAND, 700, 'middle');
    var b = caption(f.source, 'source', 530, a.next+3, 785, 45, 56, '#584438', K.SANS, 600, 'middle');
    var bottom = b.next - (f.source ? 0 : 35);
    var paper = 'M69 1278l79 6 65 -7 151 7 88 -8 107 6 205 -5 154 8 95 -5v' +
      (bottom-1270) + 'l-56 -4 -102 10 -145 -9 -142 6 -134 -9 -123 9 -151 -7 -91 6Z';
    return svg + '<g transform="translate(0 ' + (35*(1-p0)) + ')"><g transform="rotate(-2 540 1410)">' +
      '<path d="' + paper + '" fill="#292117" opacity=".3" transform="translate(5 13)"/>' +
      '<path d="' + paper + '" fill="#FFF9E9"/>' +
      '<path d="M97 1294l146 -70 20 52 -138 70Z" fill="#FF9772" opacity=".9"/>' +
      '<path d="M914 1319l18 -42m6 58 39 -31m-36 59 44 -4" stroke="' + pop + '" stroke-width="11" fill="none" stroke-linecap="round"/>' +
      '</g>' + a.svg + b.svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 84, y: 110, w: 912, h: 480},
      {slot: 'caption', x: 84, y: 1170, w: 912, h: 515}];
  };
})();
