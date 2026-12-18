(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var C = window.ACCaption, marks = [];
  var font = "'ACSpace', " + T.sans;
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S: .88, L: 1.12})[vars.font_scale] || 1;
    var accent = /^#[0-9a-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#9ADFFF';
    var item = C.current(marks, f.cue);
    var inline = item && vars.depth_enabled === false;
    var text = item && item.start === f.cue.t0 ? f.main.slice(item.prefix.length) : f.main;
    var x = inline ? 257 : 108;
    var y = 1380 + 26*(1 - K.easeOutCubic(f.age / .3));
    var svg = '<defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#081628" stop-opacity="0"/>' +
      '<stop offset=".64" stop-color="#061326" stop-opacity=".91"/></linearGradient></defs>' +
      '<rect y="944" width="1080" height="976" fill="url(#shade)"/>';
    var title = f.title.join(' ');
    if (title) svg += '<path d="M108 1242h62m-13 -12 13 12-13 12" fill="none" stroke="' + accent + '" stroke-width="5"/>' +
      T.line(title, 200, 1257, 48, accent, 740, font, 700);
    if (inline) svg += T.line(item.number, 104, y, 106, accent, 126, "'Anton-Regular', " + T.sans, 400);
    var a = caption(text, 'primary', x, y, 948-x, 76*scale, 92, '#FFFEF6', font, 700);
    return svg + a.svg + caption(f.source, 'source', x, a.next-14, 948-x, 43, 58, '#CBE4F9', T.sans, 500).svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    marks = C.markers(state);
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'caption', x: 100, y: 1190, w: 860, h: 445}];
  };
})();
