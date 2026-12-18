(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var display = "'Anton-Regular', " + T.sans, bold = "'Poppins-Bold', " + T.sans;
  var ink = '#20221E', orange = '#F34B1B';
  var ticks = '';
  for (var i = 0; i <= 50; i++) {
    ticks += 'M' + (90 + i * 18) + ' 655v-' + (i % 5 ? 10 : 22);
  }
  function draw(f) {
    var p = K.easeOutQuint(f.t / 0.55);
    var svg = '<path fill="#F6F3E9" d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z"/>' +
      '<path d="M90 228H990M90 1720H990" fill="none" stroke="' + ink + '" stroke-width="3"/>' +
      '<path d="' + ticks + '" stroke="' + ink + '" stroke-width="2"/>';
    // An eight-point mark turns at the page edge, away from the product.
    svg += '<g transform="translate(907 155) rotate(' + (-45 * p) + ')" fill="' + orange + '">';
    for (var j = 0; j < 4; j++) {
      svg += '<rect x="-53" y="-11" width="106" height="22" transform="rotate(' + j * 45 + ')"/>';
    }
    svg += '</g>' + T.line(f.kicker.toUpperCase(), 90, 192, 36, ink, 710, bold);
    var title = f.title.length === 1 ? T.rows(f.title[0], 865, 158, display) : f.title;
    title.slice(0, 2).forEach(function (s, j) {
      var rise = K.easeOutQuint((f.t - j * 0.075) / 0.42);
      var y = (title.length === 1 ? 493 : 408 + j * 158) + 40 * (1 - rise);
      var size = /[\u3040-\u9fff]/.test(s) ? 146 : 162;
      svg += '<g opacity="' + rise + '">' +
        T.line(s.toUpperCase(), 87, y, size, j ? orange : ink, 872, display, 800) + '</g>';
    });
    if (f.main) {
      var enter = K.easeOutQuint(f.age / 0.32);
      var main = T.block(f.main, 'primary', 187, 1406, 760, 61, 75, ink, bold);
      var source = T.block(f.source, 'source', 190, main.next - 4, 754, 42, 54, '#43463E', T.sans, 500);
      svg += '<path d="M95 1284V1343L136 1384H154" fill="none" stroke="' + orange +
        '" stroke-width="6" stroke-dasharray="142" stroke-dashoffset="' + 142 * (1 - enter) + '"/>' +
        '<circle cx="95" cy="1284" r="10" fill="' + orange + '"/>' +
        '<g transform="translate(' + 18 * (1 - enter) + ' 0)" opacity="' + (0.35 + enter * 0.65) + '">' +
        main.svg + source.svg + '</g>';
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:86, y:114, w:914, h:510}, {slot:'caption', x:84, y:1270, w:880, h:390}];
  };
})();
