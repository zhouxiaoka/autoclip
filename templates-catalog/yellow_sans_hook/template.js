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
    var kicker = (state.kicker || '').trim();

    var svg = '<defs><linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.62"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="5" stdDeviation="10" flood-color="#000" flood-opacity="0.78"/></filter></defs>';
    svg += '<rect x="0" y="1180" width="1080" height="740" fill="url(#bs)"/>';

    var vars = state.vars || {};
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#FACC15';
    var fScale = ({ S: 0.86, M: 1.0, L: 1.15 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;

    if (kicker) {
      svg += '<g transform="translate(86,210)" filter="url(#sh)">'
        + '<rect x="0" y="-28" width="' + Math.round(measureW(kicker.toUpperCase(), 26, 700, SANS) + 34) + '" height="48" rx="8" fill="' + accent + '"/>'
        + '<text x="17" y="5" font-family="' + SANS + '" font-size="26" font-weight="700" letter-spacing="1.5" fill="#09090B">' + esc(kicker.toUpperCase()) + '</text></g>';
    }

    var capD = 'YEL_IDLE';
    if (raw) {
      var mAge = Math.max(0, t - momentStart(moment));
      var p = easeOutQuint(mAge / 0.24);
      var csz = Math.round(68 * fScale);
      var lines = wrapLines(raw, 880, csz, 700, SANS, 2);
      lines.forEach(function (line) {
        var w = measureW(line, csz, 700, SANS);
        if (w > 860) csz = Math.floor(csz * 860 / w);
      });
      var y0 = lines.length === 1 ? 1405 : 1365;
      svg += '<g transform="translate(' + ((1 - p) * -28).toFixed(1) + ',0)" opacity="' + p.toFixed(2) + '" filter="url(#sh)">';
      for (var i = 0; i < lines.length; i++) {
        svg += '<text x="86" y="' + (y0 + i * Math.round(82 * fScale)) + '" font-family="' + SANS + '" font-size="' + csz + '" font-weight="700" letter-spacing="-1.2" fill="' + accent + '" stroke="#09090B" stroke-width="8" paint-order="stroke" stroke-linejoin="round">' + esc(lines[i]) + '</text>';
      }
      svg += '</g>';
      capD = 'Y:' + raw + '@' + Math.round(p * 25);
    }

    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 1300, w: 920, h: 190 }]; };
})();
