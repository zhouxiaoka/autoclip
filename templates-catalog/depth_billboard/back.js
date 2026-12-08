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
      return 'BACK_IDLE';
    }
    var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
    var mEnd = (moment && (moment.t1 != null ? moment.t1 : moment.end)) || (mStart + 2.4);
    var mAge = Math.max(0, t - mStart);
    var mRem = Math.max(0, mEnd - t);

    // Dynamic appear -> hold -> disappear rhythm! (never stays frozen on screen)
    var inP = spring(mAge, 0.30);
    var outP = mRem < 0.26 ? easeOutCubic(mRem / 0.26) : 1.0;
    var visOp = Math.min(easeOutCubic(mAge / 0.16), outP);
    if (visOp <= 0.02) {
      K.renderSvg(root, '');
      return 'BACK_GAP';
    }

    var vars = state.vars || {};
    if (vars.depth_enabled === false) {
      K.renderSvg(root, '');
      return 'BACK_OFF';
    }
    var words = raw.split(/\s+/).filter(Boolean);
    var fIdx = pickFocalIndex(words);
    var hero = (words[fIdx] || words[0] || 'FOCUS').replace(/[^A-Za-z0-9\-']/g, '').toUpperCase() || 'FOCUS';
    var mIdx = momentIndex(t);
    // Alternate crisp white & vivid accent across beats, single monumental word behind crown!
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#EF4444';
    var scaleMap = { S: 0.86, M: 1.0, L: 1.14 };
    var fScale = scaleMap[String(vars.font_scale || 'M').toUpperCase()] || 1.0;
    var fill = (mIdx % 2 === 0) ? '#F8FAFC' : accent;
    var sc = (0.86 + 0.14 * inP) * (0.94 + 0.06 * outP);
    var dy = (1 - easeOutQuint(mAge / 0.30)) * 55 + (1 - outP) * 32;

    var sz = Math.round(250 * fScale);
    var w = measureW(hero, sz, 400, POSTER);
    if (w > 980) sz = Math.max(128, Math.floor((sz * 980) / w));

    var svg = '<defs><filter id="bsh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="10" stdDeviation="16" flood-color="#000" flood-opacity="0.45"/></filter></defs>';
    svg += '<g transform="translate(540,' + (515 + dy).toFixed(1) + ') scale(' + sc.toFixed(3) + ')" opacity="' + (0.96 * visOp).toFixed(2) + '" filter="url(#bsh)">'
      + '<text x="0" y="0" text-anchor="middle" font-family="' + POSTER + '" font-size="' + sz + '" letter-spacing="4" fill="' + fill + '">' + esc(hero) + '</text></g>';
    K.renderSvg(root, svg);
    return 'BACK:' + mIdx + ':' + hero + ':' + Math.round(visOp * 30) + ':' + Math.round(dy);
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 30, y: 310, w: 1020, h: 280 }]; };
})();
