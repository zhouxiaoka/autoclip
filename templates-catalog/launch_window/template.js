(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var face = "'BarlowCondensed-Black', " + T.sans;
  var red = '#FF572F', snow = '#FFF8F0';
  var shade = '<defs><linearGradient id="fade" x2="0" y2="1">' +
    '<stop stop-color="#0E101B" stop-opacity=".68"/><stop offset=".22" stop-opacity="0"/>' +
    '<stop offset=".39" stop-opacity="0"/><stop offset=".69" stop-color="#0D1221" stop-opacity=".88"/>' +
    '<stop offset="1" stop-color="#0D1221"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#fade)"/>';
  var scale = '';
  for (var i = 0; i <= 30; i++) {
    scale += 'M78 ' + (300 + i * 22) + 'h' + (i % 5 ? 13 : 37);
  }

  function draw(f) {
    var svg = shade + '<path d="M87 217V157H147 M935 157H995V217" fill="none" stroke="' + snow + '" stroke-width="4"/>' +
      T.line(f.kicker.toUpperCase(), 124, 238, 40, snow, 784, face, 900);
    if (f.duration > 0) {
      var y = 960 - 660 * K.clamp01(f.t / f.duration);
      svg += '<path d="' + scale + '" stroke="#FFF" stroke-opacity=".8" stroke-width="3"/>' +
        '<path d="M71 ' + y + 'h62l-16 -15v30l16 -15" stroke="' + red + '" stroke-width="7" fill="' + red + '"/>';
    }
    if (f.title.length && f.t < 3.2) {
      var p = K.easeOutQuint(f.t / .5);
      var title = T.line(f.title.join(' ').toUpperCase(), 84, 1245, 202, snow, 862, face, 900);
      svg += '<g opacity="' + K.clamp01((3.2 - f.t) / .55) + '" transform="translate(0 ' + 64*(1-p) + ')">' +
        '<g transform="translate(0 -' + (11 + 48*(1-p)) + ')" stroke="' + red +
        '" stroke-width="4" fill-opacity="0">' + title + '</g>' + title + '</g>';
    }
    if (f.main) {
      var main = T.block(f.main, 'primary', 100, 1405, 826, 63, 78, snow, T.sans, 700);
      var enter = K.easeOutCubic(f.age / .24);
      svg += '<path stroke="' + red + '" stroke-width="8" d="M98 1303h' + (35 + enter * 122) + '"/>' +
        main.svg + T.block(f.source, 'source', 101, main.next + 1, 828, 44, 54, '#E5E4EC', T.sans, 500).svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:72, y:1022, w:893, h:265}, {slot:'caption', x:83, y:1294, w:864, h:385}];
  };
})();
