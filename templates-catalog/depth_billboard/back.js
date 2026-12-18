(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    var v = S.vars(state, '#EF4444');
    if (!f.main || !v.depth) return '';
    var word = S.focus(f), p = K.easeOutQuint(f.age/.42);
    var y = 328 + 70*(1-p);
    return '<g opacity="' + p + '" transform="translate(540 0) scale(' + (.9+.1*p) + ' 1)">' +
      T.line(word, 8, y+11, 286*v.scale, v.color, 962, K.POSTER, 400, 'middle') +
      T.line(word, 0, y, 286*v.scale, '#FFFBF2', 962, K.POSTER, 400, 'middle') + '</g>';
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
