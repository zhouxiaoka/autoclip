(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, PLAYFAIR = K.PLAYFAIR, PLAYFAIR_I = K.PLAYFAIR_I;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines, momentStart = K.momentStart, momentEnd = K.momentEnd;
  function pickFocalIndex(w) { return K.pickFocalIndex(w, { this: 1, just: 1, how: 1 }); }
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);

    var svg = '<defs><linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.58"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="5" stdDeviation="10" flood-color="#000" flood-opacity="0.7"/></filter></defs>';
    svg += '<rect x="0" y="1220" width="1080" height="700" fill="url(#bs)"/>';

    var capD = 'LIME_IDLE';
    if (raw) {
      var mStart = momentStart(moment);
      var mDur = Math.max(0.4, momentEnd(moment) - mStart);
      var mAge = Math.max(0, t - mStart);
      var words = raw.split(/\s+/).filter(Boolean);
      var activeIdx = Math.min(words.length - 1, Math.floor((mAge / mDur) * words.length));

      var fsz = 58;
      var lines = wrapLines(raw, 880, fsz, 700, SANS, 2);
      var y0 = lines.length === 1 ? 1425 : 1380;
      var wCounter = 0;

      for (var i = 0; i < lines.length; i++) {
        var lnWords = lines[i].split(/\s+/);
        var totalW = 0;
        for (var k = 0; k < lnWords.length; k++) totalW += measureW(lnWords[k] + (k < lnWords.length - 1 ? ' ' : ''), fsz, 700, SANS);
        var xCur = Math.round(540 - totalW / 2);
        var yLine = y0 + i * 82;
        for (var j = 0; j < lnWords.length; j++) {
          var w = lnWords[j];
          var ww = measureW(w, fsz, 700, SANS);
          var isAct = (wCounter === activeIdx);
          if (isAct) {
            svg += '<rect x="' + (xCur - 14) + '" y="' + (yLine - 54) + '" width="' + Math.round(ww + 28) + '" height="72" rx="14" fill="#A3E635" filter="url(#sh)"/>'
              + '<text x="' + xCur + '" y="' + yLine + '" font-family="' + SANS + '" font-size="' + fsz + '" font-weight="700" fill="#09090B">' + esc(w) + '</text>';
          } else {
            svg += '<text x="' + xCur + '" y="' + yLine + '" font-family="' + SANS + '" font-size="' + fsz + '" font-weight="700" fill="#FFFFFF" stroke="#09090B" stroke-width="6" paint-order="stroke" filter="url(#sh)">' + esc(w) + '</text>';
          }
          xCur += Math.round(measureW(w + ' ', fsz, 700, SANS));
          wCounter++;
        }
      }
      capD = 'L:' + raw + '@' + activeIdx;
    }

    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 1315, w: 920, h: 190 }]; };
})();
