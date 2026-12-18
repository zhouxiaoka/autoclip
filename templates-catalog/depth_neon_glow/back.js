(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    var v = S.vars(state, '#22D3EE');
    if (!f.main || !v.depth) return '';
    var p = K.easeOutCubic(f.age/.56);
    var tube = T.line(S.focus(f), 540, 240, 225*v.scale, 'none', 930, K.SANS, 700, 'middle');
    return '<defs><filter id="halo" x="-30%" y="-50%" width="160%" height="200%">' +
      '<feGaussianBlur stdDeviation="11"/></filter></defs><g stroke-linejoin="round" stroke="' + v.color +
      '" opacity="' + (.16+.84*p) + '" stroke-dasharray="' + (1100*p) + ' 1200">' +
      '<g filter="url(#halo)" stroke-width="13">' + tube + '</g>' +
      '<g stroke-width="6">' + tube + '</g><g stroke="#E2FFFF" stroke-width="2">' + tube + '</g></g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook',x:38,y:55,w:1004,h:320}];
  };
})();
