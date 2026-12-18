(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var display = "'BarlowCondensed-Black', " + T.sans;
  var paper = '#EEECD6', green = '#193A2F', amber = '#F5B332';
  var base = '<path fill="' + green + '" d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z"/>' +
    '<path fill="' + paper + '" d="M0 0H1080V602H0Z"/>' +
    '<path fill="' + amber + '" d="M0 1264H1080V1282H0Z"/>' +
    '<path stroke="#92A793" stroke-width="3" d="M100 1687H950M100 183H967"/>';
  var ticks = '', blades = '';
  for (var i = 0; i < 48; i++) {
    ticks += '<path transform="rotate(' + i*7.5 + ')" d="M0 -102v' + (i%4 ? 10 : 19) + '"/>';
  }
  for (var b = 0; b < 6; b++) {
    blades += '<path transform="rotate(' + b*60 + ')" d="M0 -36L-46 -63A78 78 0 0 1 31 -71L31 -18Z"/>';
  }
  function draw(f) {
    var svg = base + '<g transform="translate(834 303) scale(.85)"><circle r="114" fill="' + green + '"/>' +
      '<g stroke="' + paper + '" stroke-width="3">' + ticks + '</g>' +
      '<g fill="' + amber + '" stroke="' + green + '" stroke-width="4" transform="rotate(' + 60*K.easeOutCubic(f.t/.82) + ')">' +
      blades + '</g><circle r="26" fill="#0B2117"/><circle cx="-7" cy="-9" r="7" fill="white"/></g>' +
      T.line(f.kicker.toUpperCase(), 101, 310, 43, green, 576, T.sans, 700) +
      T.line(f.title.join(' ').toUpperCase(), 92, 552, 174, green, 882, display, 900);
    // The viewfinder corners settle along the picture edges, away from the subject.
    var inset = 24+46*(1-K.easeOutCubic(f.t/.58));
    svg += '<g stroke="' + amber + '" fill="none" stroke-width="9">';
    for (var j = 0; j < 4; j++) {
      var dx = j%2 ? -1 : 1, dy = j<2 ? 1 : -1;
      svg += '<path transform="translate(' + (540-dx*(540-inset)) + ' ' + (960-dy*(304-inset)) +
        ') scale(' + dx + ' ' + dy + ')" d="M0 52V0H52"/>';
    }
    svg += '</g>';
    if (f.main) {
      var main = caption(f.main, 'primary', 109, 1420, 835, 70, 85, paper, T.sans, 700);
      var sub = caption(f.source, 'source', 110, main.next, 826, 45, 55, '#FFCF71', T.sans, 500);
      svg += main.svg + sub.svg + '<rect x="100" y="1679" width="' +
        (121*K.easeOutQuint(f.age/.4)) + '" height="17" fill="' + amber + '"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:90, y:176, w:895, h:420}, {slot:'caption', x:85, y:1316, w:886, h:390}];
  };
})();
