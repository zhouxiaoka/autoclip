(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var sans = "'Poppins-Bold', " + T.sans;
  var cream = '#FFF7D8', blue = '#073C4A';
  var colors = ['#D7522B','#F28240','#FFB54A','#FFE590'];
  var sea = '<defs><linearGradient id="sea" x2="0" y2="1">' +
    '<stop stop-color="#132F3A" stop-opacity=".4"/><stop offset=".42" stop-opacity="0"/>' +
    '<stop offset=".56" stop-opacity="0"/><stop offset=".74" stop-color="#032F3D" stop-opacity=".85"/>' +
    '<stop offset="1" stop-color="#062D3D"/></linearGradient>' +
    '<clipPath id="circle"><circle r="146"/></clipPath></defs>' +
    '<rect width="1080" height="1920" fill="url(#sea)"/>';
  var sunset = '<g clip-path="url(#circle)"><rect x="-150" y="-150" width="300" height="148" fill="#FFDB62"/>';
  for (var j = 0; j < 5; j++) {
    sunset += '<rect x="-150" y="' + (6+31*j) + '" width="300" height="' + (27-2*j) +
      '" fill="' + colors[Math.max(0,3-j)] + '"/>';
  }
  sunset += '</g>';
  function draw(f) {
    var rise = K.easeOutCubic(f.t/.85);
    var svg = sea + '<g transform="translate(540 ' + (269+40*(1-rise)) + ')">' + sunset + '</g>';
    if (f.title.length) {
      svg += '<g transform="rotate(-6 540 421)" paint-order="stroke" stroke-linejoin="round">';
      var layers = [blue, colors[0], colors[2], cream];
      layers.forEach(function (color,i) {
        svg += '<g stroke="' + (i===3 ? blue : color) + '" stroke-width="' + (i===3 ? 13 : 20) + '">' +
          T.line(f.title.join(' '), 540, 454+(3-i)*13, 190, color, 797, italic, 400, 'middle') + '</g>';
      });
      svg += '</g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 530, 1410, 848, 64, 80, cream, sans, 700, 'middle');
      svg += main.svg + caption(f.source, 'source', 530, main.next, 828, 46, 54, '#FFD785', T.sans, 600, 'middle').svg;
    }
    var lift = f.main ? 48*(1-K.easeOutQuint(f.age/.6)) : 0;
    colors.forEach(function (color,i) {
      svg += '<path transform="translate(0 ' + (lift+32*i) + ')" d="M-60 1642C174 1930 535 1560 1140 1810" ' +
        'stroke="' + color + '" stroke-width="34" fill="none"/>';
    });
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:90, y:110, w:899, h:491}, {slot:'caption', x:92, y:1315, w:875, h:357}];
  };
})();
