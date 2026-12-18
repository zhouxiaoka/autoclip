(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var font = "'Poppins-ExtraBold', " + T.sans;
  function draw(f) {
    var vars = state.vars || {};
    var scale = ({S: .88, L: 1.12})[vars.font_scale] || 1;
    var accent = /^#[0-9a-f]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#FFDC19';
    var heavy = "'Anton-Regular', " + T.sans;
    var svg = '<defs><linearGradient id="fire" x2="0" y2="1">' +
      '<stop stop-opacity="0"/><stop offset=".6" stop-opacity=".89"/></linearGradient></defs>' +
      '<rect y="956" width="1080" height="964" fill="url(#fire)"/>';
    if (f.title.length && f.t < 3.2) {
      svg += '<g opacity="' + K.clamp01((3.2-f.t)/.4) + '">' +
        '<path d="M110 160l-22 64m48-64-22 64m48-64-22 64" stroke="' + accent + '" stroke-width="15"/>' +
        T.line(f.title.join(' ').toUpperCase(), 188, 219, 68, '#FFF', 722, heavy, 400) + '</g>';
    }
    if (!f.main) return svg;
    // Strike a short final word only when the lead-in still fits on a single line.
    var hit = f.main.match(/^([A-Za-z'’ -]{1,15})\s+([a-zA-Z]{3,11}[.!?]?)$/);
    var fall = 1 - K.easeOutCubic(f.age / .19);
    var recoil = Math.sin(Math.PI * K.clamp01((f.age - .19) / .2));
    var offset = -92 * fall - 14 * recoil;
    var main, next;
    if (hit) {
      main = '<g data-track="primary">' +
        T.line(hit[1].toUpperCase(), 540, 1236, 68*scale, '#FFF', 826, font, 800, 'middle') +
        T.line(hit[2].toUpperCase(), 540, 1445, 207*scale, accent, 858, heavy, 400, 'middle') + '</g>';
      next = 1525;
    } else {
      var a = caption(f.main, 'primary', 540, 1340, 858, 80*scale, 101, accent, font, 800, 'middle');
      main = a.svg;
      next = a.next-12;
    }
    var flash = K.clamp01((f.age-.14)/.09) * (1-K.clamp01((f.age-.24)/.21));
    return svg + '<g transform="translate(0 ' + offset + ')">' +
      '<g transform="translate(5 9)" fill="black" stroke="black" stroke-width="9" stroke-linejoin="round">' +
      '<path d="M103 1467h874" stroke="' + accent + '" opacity="' + flash + '"/></g>' +
      '<g style="paint-order:stroke;stroke:#090909;stroke-width:7;stroke-linejoin:round">' + main + '</g></g>' +
      caption(f.source, 'source', 540, next, 816, 44, 58, '#FFF', T.sans, 600, 'middle').svg;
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
