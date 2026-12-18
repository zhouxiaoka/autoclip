(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var body = "'ACSpace', " + T.sans;
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S:.89, L:1.1})[vars.font_scale] || 1;
    var accent = /^#[a-f\d]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#95F0C9';
    var svg = '<defs><linearGradient id="shade" x2="0" y2="1">' +
      '<stop stop-color="#041B18" stop-opacity="0"/><stop offset=".52" stop-color="#031914" stop-opacity=".94"/>' +
      '<stop offset="1" stop-color="#031914"/></linearGradient></defs>' +
      '<rect y="925" width="1080" height="995" fill="url(#shade)"/>';
    var label = vars.depth_enabled === false && /\d/.test(f.title.join(' ')) ? f.title.join(' ') : f.kicker;
    if (label) {
      svg += '<path fill="' + accent + '" d="M99 1211h29v29H99Zm40 0h10v29h-10Z"/>' +
        T.line(label.toUpperCase(), 176, 1242, 43, accent, 725, body, 700);
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 96, 1376, 844, 76*scale, 94, '#FCFFF5', body, 700);
      var sub = caption(f.source, 'source', 99, main.next, 840, 46*scale, 60, accent, T.sans, 600);
      var u = K.easeOutCubic(f.age/.42);
      svg += '<g transform="translate(' + (18*(1-u)) + ' 0)">' + main.svg + '</g>' + sub.svg +
        '<path d="M98 1690h' + (841*u) + '" stroke="' + accent + '" stroke-width="3" stroke-dasharray="12 8"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption', x:84, y:1190, w:900, h:518}];
  };
})();
