(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  function draw(f) {
    var t = f.t, moment = f.cue, vars = state.vars || {};
    var accent = /^#[\da-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#FFFBEB';
    var scale = ({S:.88, L:1.12})[vars.font_scale] || 1;
    var titleText = f.title.join(' ');
    var shade = 932 - (titleText ? 404*K.clamp01((3.2-t)/.42) : 0);
    var svg = '<defs><linearGradient id="pool" x2="0" y2="1">' +
      '<stop stop-color="#051A18" stop-opacity="0"/><stop offset=".45" stop-color="#041715" stop-opacity=".78"/>' +
      '<stop offset="1" stop-color="#021B1A" stop-opacity=".95"/></linearGradient></defs>' +
      '<rect y="' + shade + '" width="1080" height="' + (1920-shade) + '" fill="url(#pool)"/>';
    if (titleText && t < 3.2) {
      var hasCjk = /[\u3040-\u9fff]/.test(titleText);
      var size = hasCjk ? 130 : 169;
      var font = hasCjk ? "Songti SC, SimSun, serif" : K.SERIF;
      var lines = f.title.length > 1 ? [f.title[0], f.title.slice(1).join(' ')] :
        T.rows(titleText, 838, size, font, 400);
      var fade = K.clamp01((3.2-t)/.42);
      var p = K.easeOutQuint(t/.75), q = K.easeOutCubic((t-.17)/.72);
      var y = lines.length > 1 ? 1005 : 1138;
      svg += '<g opacity="' + fade + '">' +
        '<path d="M108 ' + (y-195) + 'h' + (76*p) + '" stroke="#FAD498" stroke-width="4"/>' +
        T.line(f.kicker, 206, y-181, 36, '#FFE3B7', 723, K.SANS, 600) +
        '<g opacity="' + (.26+.74*p) + '">' + T.line(lines[0], 99, y+42*(1-p), size, accent, 836, font, 400) + '</g>' +
        '<g opacity="' + q + '" font-style="italic">' +
        T.line(lines[1], 227, 1165+34*(1-q), size+6, accent, 704, font, 400) + '</g></g>';
    }
    if (!f.main) return svg;
    var age = t - K.momentStart(moment);
    var a = caption(f.main, 'primary', 111, 1374+24*(1-K.easeOutCubic(age/.4)), 832, 65*scale, 82, '#FFFDF6', K.SANS, 600);
    return svg + a.svg + caption(f.source, 'source', 111, a.next-6, 820, 44, 55, '#D6E8DA', T.sans, 500).svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 90, y: 758, w: 876, h: 481},
      {slot: 'caption', x: 101, y: 1280, w: 860, h: 379}];
  };
})();
