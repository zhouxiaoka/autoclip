(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var display = "'BarlowCondensed-Black', " + T.sans;
  var sans = "'Poppins-Bold', " + T.sans;
  var acid = '#E5FF43', pink = '#FD66DE', ink = '#190D23';
  var base = '<path fill="' + ink + '" d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z"/>';
  function draw(f) {
    var enter = f.main ? K.easeOutCubic(f.age/.39) : 1;
    var svg = base;
    var energy = 1-enter;
    var label = f.title.join(' ').toUpperCase();
    if (label) {
      // Render outlines behind the solid title. Pulse on cue boundaries only.
      for (var i = 3; i >= 0; i--) {
        var dy = i * (42 + 11*energy);
        svg += '<g transform="translate(0 ' + (dy-62) + ')" stroke="' + (i ? pink : ink) +
          '" stroke-width="' + (i ? 9 : 8) + '" paint-order="stroke">' +
          T.line(label, 540, 490, 272, i ? ink : acid, 916, display, 900, 'middle') + '</g>';
      }
    }
    svg += T.line(f.kicker, 540, 186, 44, pink, 682, sans, 700, 'middle');
    if (f.main) {
      var main = T.block(f.main, 'primary', 530, 1400, 846, 64, 79, '#FFF4FD', sans, 700, 'middle');
      svg += main.svg + T.block(f.source, 'source', 530, main.next, 840, 44, 55, acid, T.sans, 600, 'middle').svg;
    }
    for (var j = 0; j < 13; j++) {
      var h = 112 + 61*energy + j*7;
      svg += '<path d="M-40 ' + (1795+j*11) + 'q145 ' + (-h) + ' 290 0t290 0t290 0t290 0" ' +
        'stroke="' + (j < 7 ? pink : acid) + '" stroke-width="6" fill="none"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:62, y:121, w:956, h:519}, {slot:'caption', x:84, y:1293, w:874, h:380}];
  };
})();
