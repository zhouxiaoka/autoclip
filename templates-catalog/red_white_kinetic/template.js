(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var font = "'BarlowCondensed-BlackItalic', " + T.sans;
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S: .88, L: 1.12})[vars.font_scale] || 1;
    var accent = /^#[0-9a-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#FA243C';
    var svg = '<defs><linearGradient id="wake" x2="0" y2="1"><stop stop-color="#06172A" stop-opacity="0"/>' +
      '<stop offset="1" stop-color="#020918" stop-opacity=".94"/></linearGradient></defs>' +
      '<rect y="896" width="1080" height="1024" fill="url(#wake)"/>';
    if (f.title.length && f.t < 3.5) {
      svg += '<g transform="translate(540 201) rotate(-4)" opacity="' + K.clamp01((3.5-f.t)/.4) + '">' +
        '<path d="M-329 25H-238L-215 10L-202 48L-180 -5L-169 25H333" stroke="' + accent + '" stroke-width="14" fill="none"/>' +
        T.line(f.title.join(' ').toUpperCase(), 0, 1, 76, '#FFF', 788, font, 900, 'middle') + '</g>';
    }
    if (!f.main) return svg;
    var flip = window.ACTemplate.moments(state).findIndex(function (cue) {
      return cue.t0 === f.cue.t0;
    }) % 2 === 1;
    var side = flip ? -1 : 1, anchor = flip ? 'end' : 'start';
    var x = flip ? 916 : 128, width = 787;
    var p = K.easeOutQuint(f.age / .37);
    var color = flip ? accent : '#FFF';
    var band = flip ? '#FFF' : accent;
    var size = (f.main.length <= 16 ? 122 : 86)*scale;
    var a = caption(f.main, 'primary', x, 1384, width, size, 105, color, font, 900, anchor);
    var twoRows = a.next > 1490;
    if (twoRows) {
      a = caption(f.main, 'primary', x, 1290, width, Math.min(94, size), 106, color, font, 900, anchor);
    }
    var w = Math.min(868, K.measureW(f.main, size, 900, font) + 82);
    var y = twoRows ? 1190 : 1262;
    var h = twoRows ? 244 : 166;
    var start = flip ? x-w+40 : x-40;
    return svg + '<g transform="translate(' + (-side*64*(1-p)) + ' 0) rotate(-4 540 1384)">' +
      '<path d="M' + (start+30) + ' ' + y + 'h' + w + 'l-46 ' + h + 'h-' + w + 'Z" fill="' + band + '"/>' +
      '<path d="M' + (start+20) + ' ' + (y-19) + 'h' + w*p + '" stroke="' + color + '" stroke-width="7"/>' +
      a.svg + caption(f.source, 'source', x, a.next+6, width, 46, 56, '#FFF', T.sans, 600, anchor).svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 84, y: 110, w: 912, h: 480},
      {slot: 'caption', x: 84, y: 1170, w: 912, h: 420}];
  };
})();
