(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var state = {};
  var C = window.ACCaption, marks = [];
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S: .88, L: 1.12})[vars.font_scale] || 1;
    var accent = /^#[0-9a-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#9ADFFF';
    var item = C.current(marks, f.cue);
    if (!item || vars.depth_enabled === false) return '';
    var rise = 1 - K.easeOutQuint((f.t - item.start) / .48);
    var y = 634 + 180*rise;
    return '<g transform="translate(0 ' + (y-634) + ')">' +
      '<path d="M455 163 H984 V274 M984 593 V687 H424" fill="none" stroke="' + accent + '" stroke-width="4"/>' +
      '<path d="M922 163h62v58" fill="none" stroke="#FBF8EA" stroke-width="10"/>' +
      T.line(item.number, 948, 634, 491*scale, accent, 552, "'Anton-Regular', " + T.sans, 400, 'end') + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    marks = C.markers(state);
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 378, y: 150, w: 616, h: 728}];
  };
})();
