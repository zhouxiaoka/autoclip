(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var shout = "'Anton-Regular', " + T.sans;
  var black = '#211326';
  var background = '<defs><pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse">' +
    '<circle r="5" cx="12" cy="12" fill="#331433" fill-opacity=".48"/></pattern>' +
    '<linearGradient id="pop" x2="0" y2="1"><stop stop-color="#FF546A"/>' +
    '<stop offset=".27" stop-color="#FF546A" stop-opacity="0"/><stop offset=".53" stop-opacity="0"/>' +
    '<stop offset=".86" stop-color="#008BE7"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#pop)"/>' +
    '<path d="M0 320L686 0H0Z M1080 1070L0 1800V1920H1080Z" fill="url(#dots)"/>';
  var burst = '';
  for (var i = 0; i < 36; i++) {
    var r = i % 2 ? .77 : 1;
    var a = i * Math.PI / 18;
    burst += (i ? 'L' : 'M') + Math.round(480*r*Math.cos(a)) + ' ' + Math.round(171*r*Math.sin(a));
  }

  function draw(f) {
    var svg = background;
    if (f.title.length) {
      var angle = -5 + 8 * (1 - K.spring(f.t, .35));
      svg += '<g transform="translate(529 246) rotate(' + angle + ')">' +
        '<path d="' + burst + 'Z" fill="#FFDF31" stroke="' + black + '" stroke-width="13"/>' +
        T.line(f.title.join(' ').toUpperCase(), 0, 53, 136, black, 637, shout, 400, 'middle') + '</g>';
    }
    if (!f.main) return svg;
    var main = T.block(f.main.toUpperCase(), 'primary', 523, 1345, 743, 86, 99, black, shout, 400, 'middle');
    var sub = T.block(f.source, 'source', 523, main.next - 5, 745, 46, 56, '#313666', T.sans, 700, 'middle');
    var bottom = (f.source ? sub.next - 21 : main.next - 64) + 43;
    var bubble = 'M182 1228H307L249 1109L459 1228H848Q965 1228 965 1342V' + (bottom - 90) +
      'Q965 ' + bottom + ' 856 ' + bottom + 'H183Q85 ' + bottom + ' 85 ' + (bottom - 102) +
      'V1331Q85 1228 182 1228Z';
    var scale = .88 + .12 * K.spring(f.age, .25);
    return svg + '<g transform="translate(523 1300) scale(' + scale + ') translate(-523 -1300)">' +
      '<path d="' + bubble + '" transform="translate(11 19)" fill="' + black + '"/>' +
      '<path d="' + bubble + '" fill="#FFFCF3" stroke="' + black + '" stroke-width="13"/>' +
      main.svg + sub.svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:48, y:64, w:965, h:355}, {slot:'caption', x:77, y:1110, w:907, h:570}];
  };
})();
