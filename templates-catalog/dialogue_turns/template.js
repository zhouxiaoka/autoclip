(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  var face = "'Poppins-Bold', " + T.sans, serif = "'InstrumentSerif-Regular', Georgia, serif";
  function draw(f) {
    var active = f.cue && f.cue.speaker, names = [];
    if (active) {
      (state.moments || []).forEach(function (m) {
        if (m.speaker && names.indexOf(m.speaker) === -1) names.push(m.speaker);
      });
      if (names.length > 2) names = [active];
    }
    var index = Math.max(0, names.indexOf(active));
    var accent = index ? '#A6C7FF' : '#FFAB82';
    var svg = '<path d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z" fill="#14141B"/>';
    var lines = T.rows(f.title.join(' '), 876, 124, serif, 400);
    lines.forEach(function (line, i) {
      svg += T.line(line, 92, 403 - (lines.length-1-i)*131, 124, '#FFF4E6', 876, serif, 400);
    });
    names.forEach(function (name, i) {
      var x = i ? 568 : 96;
      svg += '<path d="M' + x + ' 613h404" stroke="' +
        (i === index ? accent : '#525260') + '" stroke-width="' + (i === index ? 9 : 3) + '"/>' +
        T.line(name, x, 574, 48, i === index ? accent : '#B6B5C2', 404, face, 700);
    });
    if (!f.main) return svg;
    var x = index ? 962 : 96, anchor = index ? 'end' : 'start';
    var a = caption(f.main, 'primary', x, 1395, 862, 65, 82, '#FFF8EF', face, 700, anchor);
    var b = caption(f.source, 'source', x, a.next+1, 858, 44, 54, accent, T.sans, 600, anchor);
    return svg + S.rise(f.age, a.svg+b.svg);
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook',x:80,y:104,w:920,h:524}, {slot:'caption',x:80,y:1300,w:920,h:372}];
  };
})();
