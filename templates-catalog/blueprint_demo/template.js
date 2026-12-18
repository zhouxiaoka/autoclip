(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-Bold', " + T.sans;
  var cyan = '#8DF8FF', white = '#F8FBFF';
  var grid = '<defs><pattern id="blue" width="54" height="54" patternUnits="userSpaceOnUse">' +
    '<path d="M0 54V0H54" fill="none" stroke="#AACDFF" stroke-opacity=".22" stroke-width="2"/></pattern>' +
    '<linearGradient id="ink" x1="0" y1="0" x2=".85" y2="1"><stop stop-color="#1335A0"/>' +
    '<stop offset=".53" stop-color="#1234D7"/><stop offset="1" stop-color="#071741"/></linearGradient></defs>';
  // The wireframe is confined to the masthead, never the screen recording.
  var figure = '<circle r="126" fill="none" stroke-width="4"/>';
  for (var i = 1; i < 6; i++) {
    var radius = (126 * Math.cos(i * Math.PI / 12)).toFixed(2);
    figure += '<ellipse rx="' + radius + '" ry="126"/><ellipse rx="126" ry="' + radius + '"/>';
  }
  var ticks = '';
  for (var n = 0; n <= 48; n++) {
    ticks += 'M' + (108 + n * 18) + ' 1710v-' + (n % 6 ? 11 : 24);
  }
  function draw(f) {
    var band = 'M0 0H1080V656H0Z M0 1264H1080V1920H0Z';
    var svg = grid + '<path d="' + band + '" fill="url(#ink)"/><path d="' + band + '" fill="url(#blue)"/>';
    var angle = -26 + 14 * K.easeOutCubic(f.t / 1.3);
    svg += '<g transform="translate(851 383) rotate(' + angle + ')" stroke="' + cyan +
      '" stroke-opacity=".8" fill="none" stroke-width="1.8">' + figure +
      '<path d="M-157 0H157 M0 -157V157"/><circle cx="126" cy="0" r="9" fill="' + cyan + '"/></g>';
    var title = f.title.length === 1 ? T.rows(f.title[0], 590, 100, bold) : f.title;
    svg += '<g fill="' + cyan + '"><path d="M102 170l22 20-22 20v-12l9-8-9-8Z"/>' +
      '<rect x="134" y="201" width="26" height="7"/></g>' +
      T.line(f.kicker, 185, 205, 35, cyan, 690, bold);
    title.slice(0, 2).forEach(function (line, i) {
      var p = K.easeOutQuint((f.t - 0.07 * i) / 0.45);
      var y = title.length === 1 ? 422 : 367 + i * 113;
      svg += '<g transform="translate(0 ' + (1 - p) * 22 + ')" opacity="' + p + '">' +
        T.line(line, 98, y, 105, i ? cyan : white, 580, bold) + '</g>';
    });
    svg += '<path d="M0 654H1080M0 1266H1080" stroke="' + cyan + '" stroke-width="4"/>';
    if (f.main) {
      var enter = K.easeOutQuint(f.age / 0.24);
      var main = T.block(f.main, 'primary', 157, 1403, 788, 58, 75, white, bold);
      var sub = T.block(f.source, 'source', 158, main.next - 6, 786, 42, 52, cyan, T.sans, 500);
      svg += '<path d="M100 1359l22 21-22 21" fill="none" stroke="' + cyan +
        '" stroke-width="10" transform="translate(' + 12 * (1 - enter) + ' 0)"/>' + main.svg + sub.svg;
    }
    if (f.duration > 0) {
      var x = 108 + 864 * K.clamp01(f.t / f.duration);
      svg += '<path d="' + ticks + ' M108 1710H972" stroke="#8BADEE" stroke-width="2"/>' +
        '<path d="M108 1710H' + x + '" stroke="' + cyan + '" stroke-width="6"/>' +
        '<path d="M' + (x - 10) + ' 1673h20l-10 12Z" fill="' + cyan + '"/>';
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:94, y:145, w:924, h:420}, {slot:'caption', x:90, y:1320, w:880, h:316}];
  };
})();
