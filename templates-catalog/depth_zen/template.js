(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    if (!f.main) return '';
    var v = S.vars(state, '#F5F0E6');
    var a = caption(f.main, 'primary', 540, 1340, 834, 92*v.scale, 110, v.color, K.SERIF, 400, 'middle');
    var b = caption(f.source, 'source', 540, a.next-21, 820, 43*v.scale, 54, '#FFF8ED', K.SANS, 500, 'middle');
    return S.shade(885, 1450, '#211810', .77) + S.rise(f.age*.68, a.svg+b.svg);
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
