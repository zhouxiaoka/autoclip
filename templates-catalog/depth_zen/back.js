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
    if (!raw) {
      K.renderSvg(root, '');
      return 'ZEN_B_IDLE';
    }
    var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
    var mEnd = (moment && (moment.t1 != null ? moment.t1 : moment.end)) || (mStart + 2.4);
    var mAge = Math.max(0, t - mStart);
    var mRem = Math.max(0, mEnd - t);
    var inP = easeOutQuint(mAge / 0.36);
    var outP = mRem < 0.28 ? easeOutCubic(mRem / 0.28) : 1.0;
    var op = Math.min(inP, outP);
    if (op <= 0.02) {
      K.renderSvg(root, '');
      return 'ZEN_B_GAP';
    }

    var vars = state.vars || {};
    if (vars.depth_enabled === false) {
      K.renderSvg(root, '');
      return 'ZEN_B_OFF';
    }
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#F5F0E6';
    var fScale = ({ S: 0.86, M: 1.0, L: 1.14 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;
    var words = raw.split(/\s+/).filter(Boolean);
    var fIdx = pickFocalIndex(words);
    var hero = (words[fIdx] || words[0] || 'PATIENCE').replace(/[^A-Za-z0-9\-']/g, '').toUpperCase();
    var sz = Math.round(195 * fScale);
    var w = measureW(hero, sz, 400, SERIF);
    if (w > 960) sz = Math.max(110, Math.floor((sz * 960) / w));
    var dy = (1 - inP) * 28 - (1 - outP) * 18;
    var svg = '<g transform="translate(540,' + (520 + dy).toFixed(1) + ')" opacity="' + (0.94 * op).toFixed(2) + '">'
      + '<text x="0" y="0" text-anchor="middle" font-family="' + SERIF + '" font-size="' + sz + '" font-weight="400" letter-spacing="2" fill="' + accent + '">' + esc(hero) + '</text></g>';
    K.renderSvg(root, svg);
    return 'ZEN_B:' + hero + ':' + Math.round(op * 25) + ':' + Math.round(dy);
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 50, y: 340, w: 980, h: 240 }]; };
})();
