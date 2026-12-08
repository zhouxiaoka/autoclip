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
    var kicker = (state.kicker || 'ISSUE 04 · EDITORIAL').toUpperCase();
    var headline = ((state.title_lines || [])[0] || 'THE ART OF CRAFT').toUpperCase();

    var svg = '<defs><linearGradient id="ts" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0.55"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></linearGradient>'
      + '<linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.65"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="8" flood-color="#000" flood-opacity="0.62"/></filter></defs>';

    svg += '<rect x="0" y="0" width="1080" height="320" fill="url(#ts)"/>'
      + '<rect x="0" y="1220" width="1080" height="700" fill="url(#bs)"/>';

    // Top refined magazine issue header with hairline rule
    svg += '<text x="72" y="168" font-family="' + SANS + '" font-size="22" font-weight="600" letter-spacing="3.5" fill="#F5F0E6" fill-opacity="0.9">' + esc(kicker) + '</text>'
      + '<text x="1008" y="168" text-anchor="end" font-family="' + PLAYFAIR_I + '" font-size="26" font-style="italic" fill="#F5F0E6" fill-opacity="0.9">' + esc(headline) + '</text>'
      + '<line x1="72" y1="188" x2="1008" y2="188" stroke="#F5F0E6" stroke-opacity="0.45" stroke-width="1.5"/>';

    var capD = 'MAG_IDLE';
    if (raw) {
      var mAge = Math.max(0, t - momentStart(moment));
      var p = easeOutQuint(mAge / 0.28);
      var words = raw.split(/\s+/).filter(Boolean);
      var fIdx = pickFocalIndex(words);
      var fsz = 56;
      var totalW = 0;
      for (var i = 0; i < words.length; i++) {
        var isF = (i === fIdx);
        totalW += measureW(words[i] + (i < words.length - 1 ? ' ' : ''), isF ? 66 : fsz, isF ? 600 : 400, isF ? PLAYFAIR_I : PLAYFAIR, isF);
      }
      var scaleFit = totalW > 900 ? (900 / totalW) : 1.0;
      var xCur = Math.round(540 - (totalW * scaleFit) / 2);
      svg += '<g transform="translate(0,' + ((1 - p) * 14).toFixed(1) + ')" opacity="' + p.toFixed(2) + '" filter="url(#sh)">';
      for (var j = 0; j < words.length; j++) {
        var isFocal = (j === fIdx);
        var sz = Math.round((isFocal ? 66 : fsz) * scaleFit);
        var fam = isFocal ? PLAYFAIR_I : PLAYFAIR;
        var wt = isFocal ? 600 : 400;
        var st = isFocal ? ' font-style="italic"' : '';
        var col = isFocal ? '#FDE68A' : '#FAF8F5';
        svg += '<text x="' + xCur + '" y="1430" font-family="' + fam + '" font-size="' + sz + '" font-weight="' + wt + '"' + st + ' fill="' + col + '">' + esc(words[j]) + '</text>';
        xCur += Math.round(measureW(words[j] + ' ', sz, wt, fam, isFocal));
      }
      svg += '</g>';
      capD = 'M:' + raw + '@' + Math.round(p * 20);
    }

    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 72, y: 140, w: 936, h: 60 }, { slot: 'caption', x: 80, y: 1350, w: 920, h: 120 }]; };
})();
