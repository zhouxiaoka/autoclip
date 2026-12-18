(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    if (!f.main) return '';
    var v = S.vars(state, '#22D3EE'), p = K.easeOutCubic(f.age/.36);
    var a = caption(f.main, 'primary', 540, 1350, 818, 70*v.scale, 86, '#F0FFFF', K.SANS, 700, 'middle');
    var b = caption(f.source, 'source', 540, a.next-6, 816, 44*v.scale, 56, '#BEF6FF', K.SANS, 500, 'middle');
    var span = Math.min(460, K.measureW(f.main, 70*v.scale, 700, K.SANS)/2+42);
    var pair = [-1,1].map(function (side) {
      return '<path d="M20 0H0v22 M0 51v22h20" fill="none" stroke-width="5" stroke="' + v.color +
        '" transform="translate(' + (540 + side*(span+54*(1-p))) + ' 1289) scale(' + (-side) + ' 1)"/>';
    });
    return S.shade(870, 1480, '#021123', .86) + S.rise(f.age, pair.join('') + a.svg + b.svg);
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:80,y:1190,w:920,h:440}];
  };
})();
