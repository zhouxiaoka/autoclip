(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var heavy = "'BarlowCondensed-BlackItalic', " + T.sans;
  var upright = "'BarlowCondensed-Black', " + T.sans;
  var lime = '#D0FF34';
  function draw(f) {
    var svg = '<defs><linearGradient id="shade" x2="0%" y2="100%">' +
      '<stop stop-color="#090616" stop-opacity=".78"/><stop offset=".31" stop-opacity="0"/>' +
      '<stop offset=".5" stop-opacity="0"/><stop offset=".86" stop-color="#090616" stop-opacity=".9"/>' +
      '<stop offset="1" stop-color="#090616"/></linearGradient></defs>' +
      '<rect width="1080" height="1920" fill="url(#shade)"/>';
    var title = f.title.join(' ').toUpperCase();
    if (title) {
      var intro = K.easeOutQuint(f.t / 0.36);
      svg += '<g transform="translate(' + (intro - 1) * 85 + ' 0) rotate(-4 520 230)" opacity="' + intro + '">' +
        '<path d="M-60 163H114L70 263H-60Z M133 163H158L114 263H89Z M177 163H189L145 263H133Z" fill="' + lime + '"/>' +
        T.line(title, 210, 245, 100, '#FFFFFF', 741, heavy, 900) + '</g>';
    }
    if (f.main) {
      var enter = K.easeOutQuint(f.age / 0.22);
      var streak = K.easeOutCubic(f.age / 0.37);
      var text = f.main.toUpperCase();
      var lines = T.rows(text, 804, 116, heavy, 900);
      var y = lines.length === 1 ? 1394 : 1300;
      var top = lines.length === 1 ? 1276 : 1182;
      svg += '<g transform="translate(0 45) rotate(-4 530 1360)">' +
        '<path d="M0 ' + (top - 6) + 'h' + 760 * streak + 'l-32 5H0Z M1080 1446H' +
        (1080 - 732 * streak) + 'l36 5H1080Z" fill="' + lime + '"/>' +
        '<g transform="translate(' + (enter - 1) * 68 + ' 0)" opacity="' + (.45 + enter * .55) + '">' +
        '<path d="M64 ' + top + 'H1010L946 1432H-8Z" fill="#100D1B" fill-opacity=".87"/>' +
        '<path d="M59 ' + top + 'h20l-67 ' + (1432 - top) + 'H-8Z" fill="' + lime + '"/>';
      svg += '<g data-track="primary">';
      lines.forEach(function (line, i) {
        var base = y + i * 110;
        var size = /[\u3040-\u9fff]/.test(line) ? 90 : 116;
        svg += T.line(line, 526, base, size, i === lines.length - 1 ? lime : '#FFFFFF', 806, heavy, 900, 'middle');
      });
      svg += '</g></g></g>';
      var source = T.block(f.source, 'source', 519, 1580, 822, 48, 54, '#FFFFFF', upright, 600, 'middle');
      svg += source.svg;
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:54, y:118, w:930, h:206}, {slot:'caption', x:54, y:1170, w:920, h:506}];
  };
})();
