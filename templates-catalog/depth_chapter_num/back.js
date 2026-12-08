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
    if (!raw) {
      K.renderSvg(root, '');
      return 'CH_B_IDLE';
    }
    var mAge = Math.max(0, t - momentStart(moment));
    var mRem = Math.max(0, momentEnd(moment) - t);
    var inP = spring(mAge, 0.34);
    var outP = mRem < 0.26 ? easeOutCubic(mRem / 0.26) : 1.0;
    var vis = Math.min(easeOutCubic(mAge / 0.16), outP);
    if (vis <= 0.02) {
      K.renderSvg(root, '');
      return 'CH_B_GAP';
    }
    var vars = state.vars || {};
    if (vars.depth_enabled === false) {
      K.renderSvg(root, '');
      return 'CH_B_OFF';
    }
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#FFFFFF';
    var fScale = ({ S: 0.86, M: 1.0, L: 1.12 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;
    var mIdx = momentIndex(t);
    var numMatch = raw.match(/^\s*#?(\d+)[\.\)\:\-]\s*/);
    var n = numMatch ? parseInt(numMatch[1], 10) : (mIdx + 1);
    var label = (n < 10 ? '0' : '') + n;
    // Slide cleanly up from behind head, crown-level y=535 so 01/02/03 is 80% readable above hair!
    var dy = (1 - easeOutQuint(mAge / 0.34)) * 70 + (1 - outP) * 40;
    var sc = 0.88 + 0.12 * inP;
    var svg = '<defs><filter id="bsh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" stdDeviation="16" flood-color="#000" flood-opacity="0.42"/></filter></defs>'
      + '<g transform="translate(540,' + (535 + dy).toFixed(1) + ') scale(' + sc.toFixed(3) + ')" opacity="' + (0.88 * vis).toFixed(2) + '" filter="url(#bsh)">'
      + '<text x="0" y="0" text-anchor="middle" font-family="' + POSTER + '" font-size="' + Math.round(380 * fScale) + '" letter-spacing="10" fill="' + accent + '" fill-opacity="0.88" stroke="' + accent + '" stroke-width="3">' + label + '</text>'
      + '</g>';
    K.renderSvg(root, svg);
    return 'CHB:' + label + ':' + Math.round(vis * 30) + ':' + Math.round(dy);
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 180, y: 200, w: 720, h: 360 }]; };
})();
