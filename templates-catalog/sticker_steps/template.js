(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var C = window.ACCaption, marks = [];
  var font = "'Poppins-ExtraBold', " + T.sans;
  var ink = '#301434', lemon = '#FFF167';
  // Alternating radii form the cut edges of the sticker.
  function seal() {
    var points = [];
    for (var j = 0; j < 32; j++) {
      var a = Math.PI*j/16, r = j%2 ? 111 : 130;
      points.push(Math.round(r*Math.cos(a)) + ',' + Math.round(r*Math.sin(a)));
    }
    return '<polygon points="' + points.join(' ') + '" fill="' + lemon + '" stroke="white" stroke-width="15" stroke-linejoin="round"/>';
  }
  var paper = seal();
  function draw(f) {
    var item = C.current(marks, f.cue);
    var text = item && item.start === f.cue.t0 ? f.main.slice(item.prefix.length) : f.main;
    var svg = '<defs><linearGradient id="ink" x2="0" y2="1"><stop stop-color="#1C071E" stop-opacity="0"/>' +
      '<stop offset=".8" stop-color="#120817" stop-opacity=".86"/></linearGradient></defs>' +
      '<rect y="942" width="1080" height="978" fill="url(#ink)"/>';
    if (f.title.length) {
      svg += '<g transform="translate(' + (item ? 378 : 118) + ' 292) rotate(-5)">' +
        '<g style="paint-order:stroke;stroke:white;stroke-width:24;stroke-linejoin:round">' +
        T.line(f.title.join(' '), 0, 0, 100, ink, item ? 558 : 790, font, 800) + '</g>' +
        '<path d="M2 38 Q124 12 260 37" fill="none" stroke="#FF6D67" stroke-linecap="round" stroke-width="16"/></g>';
    }
    if (item) {
      var age = f.t-item.start;
      var p = K.easeOutCubic(age/.26);
      var scale = .72 + .28*p + .12*Math.sin(p*Math.PI);
      svg += '<g transform="translate(208 278) rotate(' + (-11+26*(1-p)) + ') scale(' + scale + ')">' + paper +
        T.line(item.number, 0, 57, 136, ink, 155, "'Anton-Regular', " + T.sans, 400, 'middle') + '</g>' +
        '<path d="M147 455 Q82 572 268 602 M223 551L268 602 207 634" fill="none" stroke="' + lemon + '" stroke-width="17" stroke-linecap="round" stroke-linejoin="round" pathLength="1" stroke-dasharray="' + K.easeOutCubic((age-.12)/.53) + ' 1"/>';
    }
    var y = 1378 + 22*(1-K.easeOutCubic(f.age/.22));
    var a = caption(text, 'primary', 540, y, 843, 77, 94, '#FFF', font, 800, 'middle');
    return svg + '<g style="paint-order:stroke;stroke:#2B1535;stroke-width:13;stroke-linejoin:round">' + a.svg + '</g>' +
      caption(f.source, 'source', 540, a.next-14, 812, 45, 56, lemon, T.sans, 700, 'middle').svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    marks = C.markers(fill);
    renderer.setData(fill);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 84, y: 110, w: 912, h: 550},
      {slot: 'caption', x: 84, y: 1170, w: 912, h: 420}];
  };
})();
