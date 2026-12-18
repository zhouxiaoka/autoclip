(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var S = window.ACStage;
  var face = "'Poppins-Bold', " + T.sans, mint = '#8BFCD1';
  function sourceLine(f, y) {
    var words = (f.cue.en || []).filter(function (w) { return String(w.w || w.s || '').trim(); });
    var text = f.source;
    if (!text) return '';
    var plain = caption(text, 'source', 124, y, 800, 47, 59, '#F0FEFB', T.sans, 600);
    if (!words.length || K.measureW(text, 47, 600, T.sans) > 800) return plain.svg;
    var active = words.findIndex(function (word) { return f.t >= word.t0 && f.t < word.t1; });
    if (active < 0) return plain.svg;
    var stride = Math.ceil(words.length/3), pos = 0, spans = '';
    for (var i = 0; i < words.length; i++) {
      var token = String(words[i].w || words[i].s).trim();
      var start = text.indexOf(token, pos);
      if (start < 0) return plain.svg;
      var lit = Math.floor(i/stride) === Math.floor(active/stride);
      var end = start+token.length;
      spans += '<tspan fill="' + (lit ? mint : '#DBE5EB') + '">' + K.esc(text.slice(pos,end)) + '</tspan>';
      pos = end;
    }
    if (pos !== text.length) return plain.svg;
    return '<text data-track="source" x="124" y="' + y + '" font-size="47" font-weight="600" font-family="' +
      T.sans + '">' + spans + '</text>';
  }
  function draw(f) {
    if (!f.main) return '';
    var p = K.easeOutCubic(f.age/.4);
    var a = caption(f.main, 'primary', 124, 1330, 818, 68, 86, '#FFF', face, 700);
    var h = a.next-1330;
    var bracket = '<path d="M108 1272H82v' + (h-13)*p + 'h26" fill="none" stroke="' + mint + '" stroke-width="9"/>';
    var end = f.cue.t1 || f.t, progress = K.clamp01(f.age/Math.max(.01, end-K.momentStart(f.cue)));
    var rule = '<g transform="translate(124 ' + (a.next-54) + ')">' +
      '<path d="M0 0H798" stroke="#BFD5D8" stroke-opacity=".44" stroke-width="3"/>' +
      '<path d="M0 0H' + progress*798 + '" stroke="' + mint + '" stroke-width="6"/></g>';
    return S.shade(875, 1430, '#041426', .93) +
      S.rise(f.age, bracket + a.svg + rule + sourceLine(f, a.next+14));
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:80,y:1190,w:920,h:440}];
  };
})();
