(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, SERIF_I = K.SERIF_I;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText;
  var pickFocalIndex = K.pickFocalIndex;
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var svg = '<defs><linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.65"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="8" flood-color="#000" flood-opacity="0.72"/></filter></defs>';
    svg += '<rect x="0" y="1240" width="1080" height="680" fill="url(#bs)"/>';

    var capD = 'FRONT_IDLE';
    if (raw) {
      var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
      var mAge = Math.max(0, t - mStart);
      var p = easeOutQuint(mAge / 0.24);
      var words = raw.split(/\s+/).filter(Boolean);
      var fIdx = pickFocalIndex(words);
      var vars = state.vars || {};
      var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#FACC15';
      var scaleMap = { S: 0.86, M: 1.0, L: 1.16 };
      var fScale = scaleMap[String(vars.font_scale || 'M').toUpperCase()] || 1.0;
      var fsz = Math.round(56 * fScale);
      var totalW = 0;
      for (var i = 0; i < words.length; i++) totalW += measureW(words[i] + ' ', fsz, i === fIdx ? 700 : 500, SANS);
      if (totalW > 900) fsz = Math.max(38, Math.floor((fsz * 900) / totalW));
      totalW = 0;
      for (var k = 0; k < words.length; k++) totalW += measureW(words[k] + ' ', fsz, k === fIdx ? 700 : 500, SANS);
      var xCur = Math.round(540 - totalW / 2);
      svg += '<g transform="translate(0,' + ((1 - p) * 14).toFixed(1) + ')" opacity="' + p.toFixed(2) + '" filter="url(#sh)">';
      for (var j = 0; j < words.length; j++) {
        var isF = j === fIdx;
        var wt = isF ? 700 : 500;
        var col = isF ? accent : '#FFFFFF';
        svg += '<text x="' + xCur + '" y="1445" font-family="' + SANS + '" font-size="' + fsz + '" font-weight="' + wt + '" fill="' + col + '">' + esc(words[j]) + '</text>';
        xCur += Math.round(measureW(words[j] + ' ', fsz, wt, SANS));
      }
      svg += '</g>';
      capD = 'F:' + raw + '@' + Math.round(p * 20);
    }
    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 1380, w: 920, h: 120 }]; };
})();
