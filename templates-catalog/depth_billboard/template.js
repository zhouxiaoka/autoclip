(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  function draw(f) {
    if (!f.main) return '';
    var v = S.vars(state, '#EF4444');
    var a = caption(f.main, 'primary', 142, 1350, 822, 82*v.scale, 98, '#FFF', K.SANS, 700);
    var b = caption(f.source, 'source', 144, a.next-14, 808, 46*v.scale, 59, '#F9F4EA', K.SANS, 500);
    var rule = '<path d="M102 1288v' + (a.next-1367)*K.easeOutCubic(f.age/.44) +
      '" stroke="' + v.color + '" stroke-width="14"/>';
    return S.shade(942, 1482, '#09080B', .82) + S.rise(f.age, rule + a.svg + b.svg);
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
