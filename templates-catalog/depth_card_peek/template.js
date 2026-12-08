(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines, momentStart = K.momentStart, momentEnd = K.momentEnd;
  function pickFocalIndex(w) { return K.pickFocalIndex(w, { this: 1, just: 1 }); }
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var svg = '<defs><linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.65"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="8" flood-color="#000" flood-opacity="0.75"/></filter></defs>'
      + '<rect x="0" y="1240" width="1080" height="680" fill="url(#bs)"/>';
    var capD = 'CPF_IDLE';
    if (raw) {
      var vars = state.vars || {};
      var fScale = ({ S: 0.86, M: 1.0, L: 1.15 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;
      var fsz = Math.round(56 * fScale);
      var mAge = Math.max(0, t - momentStart(moment));
      var p = easeOutQuint(mAge / 0.22);
      var lines = wrapLines(raw, 880, fsz, 700, SANS, 2);
      var y0 = lines.length === 1 ? 1435 : 1395;
      svg += '<g transform="translate(0,' + ((1 - p) * 14).toFixed(1) + ')" opacity="' + p.toFixed(2) + '" filter="url(#sh)">';
      for (var i = 0; i < lines.length; i++) {
        svg += '<text x="540" y="' + (y0 + i * Math.round(68 * fScale)) + '" text-anchor="middle" font-family="' + SANS + '" font-size="' + fsz + '" font-weight="700" fill="#FFFFFF" stroke="#09090B" stroke-width="8" paint-order="stroke" stroke-linejoin="round">' + esc(lines[i]) + '</text>';
      }
      svg += '</g>';
      capD = 'CPF:' + raw + '@' + Math.round(p * 20);
    }
    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 90, y: 1340, w: 900, h: 170 }]; };
})();
