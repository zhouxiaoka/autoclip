(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var S = window.ACStage;
  function draw(f) {
    var svg = '', lines = f.title.slice();
    if (lines.length === 1) {
      var parts = lines[0].split(/\s+/);
      if (parts.length > 1) lines = [parts.slice(0,-1).join(' '), parts.pop()];
    }
    if (lines.length && f.t < 3.4) {
      var q = K.easeOutCubic(f.t/.78);
      svg += '<defs><linearGradient id="dusk" x2="0" y2="1"><stop stop-color="#171421" stop-opacity=".76"/>' +
        '<stop offset="1" stop-color="#1A1723" stop-opacity="0"/></linearGradient></defs>' +
        '<g opacity="' + K.clamp01((3.4-f.t)/.56) + '"><path d="M0 0H1080V940H0Z" fill="url(#dusk)"/>' +
        '<g style="filter:drop-shadow(0 4px 9px #180A0FB0)">' +
        T.line(lines[0], 540, 331-24*q, 157, '#FFF9F0', 842, K.SERIF, 400, 'middle') +
        '<g opacity="' + q + '" transform="rotate(-7 540 460)">' +
        T.line(lines.slice(1).join(' '), 494+68*q, 463, 202, '#FFE3AB', 774, K.SCRIPT, 400, 'middle') +
        '</g></g></g>';
    }
    if (!f.main) return svg;
    var a = caption(f.main, 'primary', 540, 1350, 836, 64, 80, '#FFFCF5', K.SANS, 600, 'middle');
    var b = caption(f.source, 'source', 540, a.next-6, 822, 44, 56, '#FDE5C1', K.SANS, 500, 'middle');
    return svg + S.shade(900, 1510, '#201A22', .78) + S.rise(f.age, a.svg+b.svg);
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:80,y:1190,w:920,h:440}, {slot:'hook',x:84,y:142,w:912,h:476}];
  };
})();
