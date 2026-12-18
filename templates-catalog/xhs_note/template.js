(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var ink = '#132326', blue = '#184BDA', paper = '#E4F1DF';
  var font = "'Poppins-ExtraBold', " + T.sans;
  var tall = "'BarlowCondensed-Black', " + T.sans;
  function draw(f) {
    var label = f.kicker || state.issue || '';
    var lines = f.title.length > 1 ? [f.title[0], f.title.slice(1).join(' ')] :
      T.rows(f.title[0], 802, 165, font, 800);
    var svg = '<path d="M0 0H1080V654H0ZM0 1266H1080V1920H0Z" fill="' + paper + '"/>' +
      '<path d="M97 221H968M97 1708H968" stroke="#97AB9A" stroke-width="3"/>' +
      '<path d="M97 221h' + (871*K.clamp01(f.t/(f.duration||1))) + '" stroke="' + blue + '" stroke-width="6"/>' +
      T.line(label.toUpperCase(), 97, 186, 60, blue, 838, tall, 900) +
      T.line(lines[0], 88, lines.length > 1 ? 397 : 488, 170, ink, 845, font, 800);
    if (lines[1]) {
      var w = Math.min(686, K.measureW(lines[1], 150, 800, font));
      var p = K.easeOutQuint((f.t-.18)/.92);
      svg += T.line(lines[1], 235, 551, 150, blue, 686, font, 800) +
        '<path d="M368 418C84 421 114 625 517 602S1093 376 654 397Q296 408 216 478" fill="none" stroke="' + blue + '" stroke-width="9" stroke-linecap="round" pathLength="1" stroke-dasharray="' + p + ' 1" transform="translate(156 0) scale(' + ((w+163)/733) + ' 1) translate(-177 0)"/>';
    }
    var guest = state.guest || {};
    var byline = [guest.name, guest.role].filter(Boolean).join(' · ');
    svg += T.line(byline, 102, 1772, 38, '#425D51', 790, T.sans, 600);
    if (!f.main) return svg;
    var y = 1408 + 18*(1-K.easeOutCubic(f.age/.3));
    var a = caption(f.main, 'primary', 160, y, 795, 69, 84, ink, font, 800);
    return svg + '<path d="M80 1355l28 26 42 -60" fill="none" stroke="' + blue + '" stroke-width="12" stroke-linecap="round"/>' +
      a.svg + caption(f.source, 'source', 160, a.next-4, 786, 46, 56, '#314C49', T.sans, 600).svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 80, y: 111, w: 920, h: 514},
      {slot: 'caption', x: 80, y: 1280, w: 920, h: 530}];
  };
})();
