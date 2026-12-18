(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var roman = "'InstrumentSerif-Regular', 'Songti SC', 'SimSun', serif";
  var italic = "'InstrumentSerif-Italic', 'Songti SC', 'SimSun', serif";
  var wine = '#560F22', paper = '#FFF1DB', blush = '#FFB89C';

  function draw(f) {
    var p = K.easeOutQuint(f.t / 0.5);
    var svg = '<path fill="' + wine + '" d="M0 0H1080V656H0Z"/>' +
      '<path fill="' + paper + '" d="M0 1264H1080V1920H0Z"/>' +
      '<path d="M86 211H990M86 222H990" stroke="' + blush + '" stroke-width="2"/>' +
      T.line(f.kicker.toUpperCase(), 88, 180, 31, paper, 828, T.sans, 600);
    var title = f.title.length === 1 ? T.rows(f.title[0], 854, 147, roman, 400) : f.title;
    title.slice(0, 2).forEach(function (line, i) {
      var y = title.length === 1 ? 487 : 382 + 150 * i;
      var size = /[\u3040-\u9fff]/.test(line) ? 125 : 160;
      svg += '<g opacity="' + p + '" transform="translate(0 ' + 30 * (1 - p) + ')">' +
        T.line(line, 534, y, size, i ? blush : paper, 855, i ? italic : roman, 400, 'middle') + '</g>';
    });
    if (f.cue && f.cue.speaker) {
      svg += T.line(f.cue.speaker.toUpperCase(), 534, 618, 31, paper, 822, T.sans, 600, 'middle');
    }
    if (f.main) {
      var q = K.easeOutCubic(f.age / 0.22);
      var main = T.block(f.main, 'primary', 207, 1402, 743, 77, 86, wine, roman, 400);
      var sub = T.block(f.source, 'source', 209, main.next - 8, 734, 39, 51, '#603538', T.sans, 500);
      svg += '<g transform="translate(0 ' + (1 - q) * 14 + ')" opacity="' + (0.4 + q * 0.6) + '">' +
        T.line('“', 77, 1510, 249, '#C73B36', 111, roman, 400) + main.svg + sub.svg + '</g>';
    }
    return svg + '<path d="M86 1718H990" stroke="' + wine + '" stroke-width="3"/>';
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:78, y:130, w:920, h:510}, {slot:'caption', x:74, y:1300, w:900, h:365}];
  };
})();
