(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, PLAYFAIR = K.PLAYFAIR, CINEMA = K.CINEMA;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines;
  var pickFocalIndex = K.pickFocalIndex;
  function momentIndex(t) { return K.momentIndex(state, t, true); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);

    var mStart = K.momentStart(moment);
    var mEnd = K.momentEnd(moment);
    var mDur = Math.max(0.4, mEnd - mStart);
    var mAge = Math.max(0, t - mStart);

    // Pure black cinema letterbox bars (top 0..420, bottom 1500..1920) — zero face occlusion ever!
    var svg = '<rect x="0" y="0" width="1080" height="420" fill="#040406"/>'
      + '<rect x="0" y="1500" width="1080" height="420" fill="#040406"/>';

    var capD = '';
    if (raw) {
      var words = raw.split(/\s+/).filter(Boolean);
      var dual = window.ACTemplate.sourceText(state, moment);
      var fsz = dual ? 54 : 76;
      words.forEach(function (w) {
        var width = measureW(w, fsz, 300, CINEMA);
        if (width > 850) fsz = Math.floor(fsz * 850 / width);
      });
      // Tight poetic editorial stack (2-3 words per line, matching #15 "Doubt / is loud.")
      var lines = wrapLines(raw, 640, fsz, 300, CINEMA, 2);
      var y0 = dual ? 1560 : (lines.length === 1 ? 1652 : 1612);
      // Progressive word-by-word reveal timed across 72% of cue duration
      var step = Math.min(0.26, (mDur * 0.72) / Math.max(1, words.length));
      var wIdx = 0;
      var visSig = [];
      for (var i = 0; i < lines.length; i++) {
        var lnWords = lines[i].split(/\s+/);
        var xCur = 92;
        var yLine = y0 + i * (dual ? 62 : 82);
        for (var j = 0; j < lnWords.length; j++) {
          var w = lnWords[j];
          var wAge = mAge - wIdx * step;
          if (wAge > 0) {
            var wp = easeOutQuint(wAge / 0.24);
            var dy = (1 - wp) * 7;
            var op = (0.96 * wp).toFixed(2);
            svg += '<text x="' + xCur + '" y="' + (yLine + dy).toFixed(1) + '" font-family="' + CINEMA + '" font-size="' + fsz + '" font-weight="300" letter-spacing="0.5" fill="#F4F4F5" opacity="' + op + '">' + esc(w) + '</text>';
            visSig.push(wIdx + ':' + Math.round(wp * 10));
          }
          xCur += Math.round(measureW(w + ' ', fsz, 300, CINEMA));
          wIdx++;
        }
      }
      capD = raw + '@' + visSig.join(',');
    }

    K.renderSvg(root, svg);
    return capD || 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 92, y: 1545, w: 720, h: 190 }]; };
})();
