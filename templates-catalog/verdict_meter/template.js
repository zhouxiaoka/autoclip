(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var font = "'ACSpace', " + T.sans, tall = "'BarlowCondensed-Black', " + T.sans;
  var red = '#FF4046';
  function draw(f) {
    // Only the speaker's explicit conclusion earns a stamp.
    var result = f.main.match(/^(verdict|结论|实测结果)\s*[:：]\s*(.{1,32})$/i);
    var body = result ? result[2].trim().toUpperCase() : f.main;
    var svg = '<path d="M0 0H1080V653H0ZM0 1267H1080V1920H0Z" fill="#101013"/>' +
      '<path d="M84 552H996M84 1654H996" stroke="#49494F" stroke-width="3"/>' +
      '<circle cx="104" cy="257" r="16" fill="' + red + '"/>' +
      T.line(f.kicker, 147, 271, 39, '#F5F4EF', 798, font, 700) +
      T.line(f.title.join(' ').toUpperCase(), 80, 484, 195, '#FFFDF4', 893, tall, 900);
    var progress = K.clamp01(f.t / (f.duration || 1));
    for (var i = 0; i <= 48; i++) {
      var x = 84 + i*19;
      svg += '<path d="M' + x + ' 623v-' + (i%6 ? 17 : 44) + '" stroke="' + (i/48 <= progress ? red : '#77777E') + '" stroke-width="5"/>';
    }
    svg += '<path d="M0 718V652H85M995 652H1080V718M0 1202V1268H85M995 1268H1080V1202" stroke="' + red + '" stroke-width="20" fill="none"/>';
    if (!body) return svg;
    var p = K.easeOutQuint(f.age/.33);
    var x0 = result ? 372 : 92;
    if (result) {
      svg += '<g transform="translate(211 1398) rotate(-7) scale(' + (1.38-.38*p) + ')">' +
        '<rect x="-121" y="-58" width="242" height="116" rx="5" stroke="' + red + '" stroke-width="7" fill="none"/>' +
        '<rect x="-108" y="-45" width="216" height="90" fill="' + red + '"/>' +
        T.line(result[1].toUpperCase(), 0, 22, 65, '#101013', 201, tall, 900, 'middle') + '</g>';
    }
    var a = caption(body, 'primary', x0, 1430+18*(1-p), 988-x0, result ? 81 : 71, 86, '#FFFDF6', result ? tall : font, 700);
    return svg + a.svg + caption(f.source, 'source', x0, a.next-8, 988-x0, 44, 54, '#D3D3D7', font, 500).svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 84, y: 155, w: 912, h: 480},
      {slot: 'caption', x: 84, y: 1270, w: 912, h: 420}];
  };
})();
