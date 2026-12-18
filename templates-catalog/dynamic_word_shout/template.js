(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var S = window.ACStage;
  function draw(f) {
    if (!f.main) return '';
    var p = K.easeOutQuint(f.age/.28);
    var split = f.main.match(/^(.{1,18})\s+([a-zA-Z0-9][\w’'-]{2,9}[.!?]?)$/);
    var svg = S.shade(800, 1510, '#100F14', .80);
    // The large beat completes the sentence. Retain punctuation and keep
    // full-length sentences together, even if the last word is very short.
    var a;
    if (split && !/[&<>]/.test(f.main) && S.stripIndex(f.main).includes(split[1] + ' ' + split[2])) {
      var lead = T.line(split[1], 0, 0, 82, '#FFF', 780, K.SANS, 700);
      var beat = T.line(split[2].toUpperCase(), 0, 214, 228, '#EBFF39', 788, K.POSTER, 400);
      a = {svg:'<g data-track="primary" transform="translate(' + (124-75*(1-p)) + ' 1198) rotate(-5)">' +
        lead + '<g transform="translate(' + (86*(1-p)) + ' 0)">' + beat + '</g></g>', next:1562};
    } else {
      a = caption(f.main, 'primary', 112, 1310, 830, 100, 118, '#EBFF39', K.POSTER, 400);
    }
    var b = caption(f.source, 'source', 116, a.next-8, 834, 46, 56, '#FFF', K.SANS, 700);
    return svg + S.rise(f.age, a.svg+b.svg);
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:80,y:1040,w:920,h:600}];
  };
})();
