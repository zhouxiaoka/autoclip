(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var script = "'InstrumentSerif-Italic', 'Songti SC', 'SimSun', serif";
  var roman = "'InstrumentSerif-Regular', 'Songti SC', 'SimSun', serif";
  var blue = '#193E67', red = '#BC4640', paper = '#F8F2DC';
  var trim = '<defs><pattern id="mail" width="112" height="32" patternUnits="userSpaceOnUse">' +
    '<path d="M0 32L21 0H55L34 32Z" fill="' + red + '"/>' +
    '<path d="M56 32L77 0H111L90 32Z" fill="' + blue + '"/></pattern></defs>' +
    '<path fill="' + paper + '" d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z"/>' +
    '<path fill="url(#mail)" d="M0 0H1080V32H0Z M0 1888H1080V1920H0Z"/>';
  var seal = '<g fill="none" stroke="' + red + '" stroke-width="4">' +
    '<circle r="110"/><circle r="97" stroke-width="2"/>' +
    '<path d="M-71 14L-11 -2V-46L0 -69L11 -46V-2L71 14V26L11 16V52L30 62V70L0 65L-30 70V62L-11 52V16L-71 26Z" fill="' + red + '"/></g>';
  for (var i = -1; i <= 1; i++) {
    seal += '<path transform="translate(0 ' + i * 19 + ')" d="M-175 60q38 -17 77 0t77 0" ' +
      'stroke="' + red + '" stroke-width="4" fill="none"/>';
  }
  function draw(f) {
    var svg = trim;
    var intro = K.easeOutQuint(f.t / .48);
    var title = f.title.length === 1 ? T.rows(f.title[0], 610, 156, script, 400) : f.title;
    svg += T.line(f.kicker.toUpperCase(), 96, 189, 30, red, 596, T.sans, 600);
    svg += '<g transform="translate(0 ' + 23 * (1 - intro) + ') rotate(-5 376 420)" opacity="' + intro + '">';
    title.slice(0, 2).forEach(function (s, j) {
      var y = title.length === 1 ? 470 : 367 + j * 155;
      svg += T.line(s, 97, y, /[\u3040-\u9fff]/.test(s) ? 122 : 177, blue, 609, script, 400);
    });
    svg += '</g>';
    var stamp = K.easeOutQuint((f.t - .17) / .22);
    svg += '<g transform="translate(853 309) rotate(28) scale(' + (1.45 - .45 * stamp) +
      ')" opacity="' + stamp * .92 + '">' + seal + '</g>';
    svg += '<path d="M0 648H1080 M0 1272H1080" stroke="#E5DABD" stroke-width="10" stroke-dasharray="4 11"/>';
    if (f.main) {
      var cjk = /[\u3040-\u9fff]/.test(f.main);
      var main = T.block(f.main, 'primary', 100, 1415, 837, cjk ? 61 : 79, 90, blue, roman, 400);
      var sub = T.block(f.source, 'source', 103, main.next - 4, 830, 40, 54, '#2F4B64', T.sans, 500);
      var p = K.easeOutCubic(f.age / .48);
      // Skip the rule that would run through a wrapped translation.
      var rules = '';
      for (var y = 1444; y <= 1714; y += 90) {
        if (y < main.next || y >= sub.next - 34) rules += 'M96 ' + y + 'H955';
      }
      svg += '<path d="' + rules + '" stroke="#C9C5AB" stroke-width="2"/>' +
        '<path d="M99 1325q47 -12 108 -4" fill="none" stroke="' + red + '" stroke-width="6" pathLength="1" ' +
        'stroke-dasharray="1" stroke-dashoffset="' + (1 - p) + '"/>' + main.svg + sub.svg;
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:70, y:126, w:930, h:495}, {slot:'caption', x:92, y:1306, w:868, h:377}];
  };
})();
