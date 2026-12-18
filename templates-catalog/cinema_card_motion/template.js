(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var font = "'Poppins-Bold', " + T.sans;
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S: .88, L: 1.12})[vars.font_scale] || 1;
    var accent = /^#[0-9a-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#9BFFE4';
    var title = f.title, open = title.length && f.t < 3.6;
    var fade = open ? K.clamp01((3.6 - f.t) / .55) : 0;
    var p = K.easeOutQuint(f.t / .84);
    var svg = '<defs><linearGradient id="night" x2="0" y2="1">' +
      '<stop stop-color="#021732" stop-opacity="' + .8 * fade + '"/><stop offset=".42" stop-opacity="0"/>' +
      '<stop offset=".56" stop-opacity="0"/><stop offset=".79" stop-color="#041D2B" stop-opacity=".83"/>' +
      '<stop offset="1" stop-color="#021427" stop-opacity=".98"/></linearGradient>' +
      '<linearGradient id="light"><stop stop-color="' + accent + '" stop-opacity="0"/>' +
      '<stop offset=".56" stop-color="' + accent + '"/><stop offset="1" stop-color="#FFF2C7"/></linearGradient></defs>' +
      '<rect width="1080" height="1920" fill="url(#night)"/>';
    if (open) {
      var x = 940 + (1 - p) * 60;
      var u = .12 + .88 * K.easeOutCubic(f.t / 2.8);
      var serif = "'InstrumentSerif-Regular', " + T.sans;
      var lines = title.length > 1 ? [title[0], title.slice(1).join(' ')] : T.rows(title[0], 760, 200, serif, 400);
      svg += '<g opacity="' + fade + '">' +
        T.line(f.kicker, x, 182, 36, accent, 722, font, 700, 'end') +
        T.line(lines[0], x, lines.length > 1 ? 363 : 486, 203, '#FFFBEF', 776, serif, 400, 'end') +
        T.line(lines[1], x - 12, 535, 214, '#FFFBEF', 756, "'InstrumentSerif-Italic', " + T.sans, 400, 'end') +
        '<path d="M72 697 Q520 695 1000 564" fill="none" stroke="url(#light)" stroke-width="4" pathLength="1" stroke-dasharray="' + u + ' 1"/>' +
        '<g transform="translate(' + (72 + 896*u + 32*u*u) + ' ' + (697 - 4*u - 129*u*u) + ')">' +
        '<circle r="26" fill="' + accent + '" opacity=".19"/><path d="M-64 0 Q0 -3 0 -59 Q3 -3 64 0 Q3 3 0 59 Q-3 3 -64 0" fill="#FFFCE3"/></g></g>';
    }
    if (!f.main) return svg;
    var y = 1390 + 20 * (1 - K.easeOutCubic(f.age / .32));
    var a = caption(f.main, 'primary', 540, y, 850, 60*scale, 78, '#FFFDF3', font, 700, 'middle');
    return svg + a.svg + caption(f.source, 'source', 540, a.next, 820, 44, 58, accent, T.sans, 500, 'middle').svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 84, y: 110, w: 912, h: 590},
      {slot: 'caption', x: 84, y: 1170, w: 912, h: 420}];
  };
})();
