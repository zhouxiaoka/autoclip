(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var bold = "'Anton-Regular', " + T.sans;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var body = "'Poppins-ExtraBold', " + T.sans;
  var ink = '#1A151E', violet = '#BFA5FF', acid = '#E4FE61', paper = '#FFF9ED';
  var tear = 'M0 0';
  for (var x = 12; x <= 1080; x += 12) {
    tear += 'L' + x + ' ' + Math.round(8*Math.sin(x*.384)+5*Math.sin(x*.133));
  }
  var sheet = '<path fill="' + violet + '" d="M0 0H1080V656H0Z"/>' +
    '<path fill="' + ink + '" d="M0 1264H1080V1920H0Z"/>' +
    '<path transform="translate(0 633)" fill="' + paper + '" d="' + tear + 'V23H0Z"/>' +
    '<path transform="translate(0 1281)" fill="' + paper + '" d="' + tear + 'V550H0Z"/>';
  var burst = '';
  for (var i=0; i<9; i++) burst += '<rect x="-8" y="-83" width="16" height="166" transform="rotate(' + (i*20) + ')"/>';

  function draw(f) {
    var svg = sheet;
    var lines = f.title.length>1 ? [f.title[0], f.title.slice(1).join(' ')] :
      T.rows(f.title[0], 566, 187, bold, 400);
    if (lines.length) {
      var angle = -7+4*(1-K.easeOutQuint(f.t/.51));
      var y = lines.length===1 ? 347 : 253;
      svg += '<g transform="translate(114 ' + y + ') rotate(' + angle + ')">' +
        '<path fill="' + ink + '" d="M-18 -127L628 -113L610 108L-30 121Z"/>' +
        T.line(lines[0].toUpperCase(), 9, 66, 178, paper, 572, bold, 400) + '</g>';
      if (lines[1]) {
        svg += '<g transform="translate(348 ' + (437+38*(1-K.easeOutCubic(f.t/.4))) + ') rotate(5)">' +
          '<path fill="' + acid + '" d="M-29 -115L606 -133L636 86L-14 112Z"/>' +
          T.line(lines[1], 9, 55, 199, ink, 554, italic, 400) + '</g>';
      }
      svg += '<g fill="' + ink + '" transform="translate(858 224) rotate(' + 35*K.easeOutQuint(f.t/.72) + ')">' +
        burst + '</g><path fill="#F388AF" opacity=".88" d="M55 197L272 102L302 167L79 258Z"/>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 104, 1422, 838, 60, 77, ink, body, 800);
      svg += '<g transform="translate(' + (12*(1-K.easeOutQuint(f.age/.25))) + ' 0)">' +
        main.svg + '</g>' + caption(f.source, 'source', 106, main.next, 828, 44, 54, '#604092', T.sans, 600).svg;
      if (f.cue.speaker) {
        var w = Math.min(696, K.measureW(f.cue.speaker, 46, 800, body)+69);
        svg += '<g transform="translate(105 1736) rotate(-3)"><rect y="-55" width="' + w + '" height="85" fill="' +
          violet + '"/>' + T.line(f.cue.speaker, 33, 2, 46, ink, w-66, body, 800) + '</g>';
      }
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:51, y:83, w:975, h:542}, {slot:'caption', x:89, y:1317, w:876, h:463}];
  };
})();
