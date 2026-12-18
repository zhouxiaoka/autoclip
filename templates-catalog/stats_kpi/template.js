(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var display = "'BarlowCondensed-BlackItalic', " + T.sans;
  var body = "'Poppins-Bold', " + T.sans;
  var fades = '<defs><linearGradient id="tarmac" x2="0" y2="1">' +
    '<stop stop-color="#0B0E1B"/><stop offset=".39" stop-color="#0B0E1B" stop-opacity="0"/>' +
    '<stop offset=".59" stop-color="#080C13" stop-opacity="0"/><stop offset=".74" stop-color="#060A14" stop-opacity=".95"/>' +
    '<stop offset="1" stop-color="#060912"/></linearGradient></defs><rect width="1080" height="1920" fill="url(#tarmac)"/>';
  function draw(f) {
    var vars = state.vars || {}, title = f.title.join(' ');
    var accent = /^#[a-f\d]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#FF591C';
    var scale = ({S:.87, L:1.1})[vars.font_scale] || 1;
    var svg = fades, u = K.easeOutQuint(f.t/.56);
    if (/\d/.test(title)) {
      // Keep signs, decimal separators and currency. Avoid separating ambiguous ranges.
      var parts = f.title[0].match(/^([$€£¥]?[+\-−]?\d[\d,.]*)\s*([a-zA-Z°/²³]+)$/);
      var number = parts ? parts[1] : f.title[0];
      var unit = parts ? parts[2] : '';
      var value = f.title.slice(1).join(' ') || f.kicker;
      var width = Math.min(unit ? 641 : 853, K.measureW(number, 307, 900, display));
      svg += '<g transform="translate(' + (-52*(1-u)) + ' 0)">' +
        T.line(number, 74, 391, 307, '#FFFFFF', width, display, 900) +
        T.line(unit, 106+width, 389, 128, accent, 182, display, 900) +
        '<g transform="translate(92 425) skewX(-16)" fill="' + accent + '">' +
        '<rect width="' + 625*u + '" height="19"/><path d="M646 0h52v19h-52Zm72 0h38v19h-38Zm58 0h22v19h-22Z"/></g>' +
        T.line(value.toUpperCase(), 89, 519, 57, 'white', 838, body, 700) + '</g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 105, 1421, 839, 65*scale, 84, 'white', body, 700);
      var p = K.easeOutQuint(f.age/.38);
      svg += '<path d="M102 1310l11 -35h' + 201*p + 'l-11 35Z" fill="' + accent + '"/>' +
        '<g transform="translate(0 ' + 15*(1-p) + ')">' + main.svg + '</g>' +
        caption(f.source, 'source', 107, main.next-3, 838, 45*scale, 56, '#FFE5D6', T.sans, 600).svg;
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
    return [{slot:'hook', x:60, y:105, w:930, h:446}, {slot:'caption', x:85, y:1260, w:880, h:430}];
  };
})();
