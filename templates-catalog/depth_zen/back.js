(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    var v = S.vars(state, '#F5F0E6'), title = S.stripIndex(f.title.join(' '));
    if (!v.depth || !title || f.t >= 2.6 || !f.main ||
        f.main.toLowerCase().includes(title.toLowerCase())) return '';
    var p = K.easeOutCubic(f.t/.66);
    return '<g opacity="' + p*K.clamp01((2.6-f.t)/.46) + '" style="filter:drop-shadow(0 4px 12px #38261B55)">' +
      T.line(title, 540, 231 + 44*(1-p), 210*v.scale, v.color, 910, K.SERIF_I, 400, 'middle') + '</g>';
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
