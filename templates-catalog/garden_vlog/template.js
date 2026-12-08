(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, SCRIPT = K.SCRIPT, HAND = K.HAND;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines;
  function pickFocalIndex(w) { return K.pickFocalIndex(w, { this: 1, just: 1 }); }
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var mIdx = momentIndex(t);

    var svg = '<defs>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="8" flood-color="#000" flood-opacity="0.45"/></filter>'
      + '</defs>';

    var capD = '';
    if (raw) {
      var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
      var mAge = Math.max(0, t - mStart);
      var words = raw.toLowerCase().split(/\s+/).filter(Boolean);
      var p1 = easeOutQuint(mAge / 0.24);
      var p2 = spring(Math.max(0, mAge - 0.10), 0.28);
      // Gentle organic hand-drawn jitter (deterministic sine, zero Math.random!)
      var jRot = Math.sin(t * 7.5 + mIdx) * 1.4;
      var jDy = Math.cos(t * 6.0 + mIdx) * 2.2;

      // Alternate between (A) solid top + hollow bubbly word below, and (B) full hollow bubbly line — exact #01 rhythm!
      var isAllHollow = (mIdx % 2 === 1);
      if (!isAllHollow && words.length >= 2) {
        var topPhrase = words.slice(0, Math.max(1, words.length - 1)).join(' ');
        var hollowWord = words[words.length - 1];
        var szTop = 82;
        var wtTop = measureW(topPhrase, szTop, 700, SANS);
        if (wtTop > 900) szTop = Math.max(52, Math.floor((szTop * 900) / wtTop));

        svg += '<g transform="translate(540,' + (248 + (1 - p1) * 16).toFixed(1) + ')" opacity="' + p1.toFixed(2) + '" filter="url(#sh)">'
          + '<text x="0" y="0" text-anchor="middle" font-family="' + SANS + '" font-size="' + szTop + '" font-weight="700" letter-spacing="-1.5" fill="#FFFFFF">' + esc(topPhrase) + '</text></g>';

        var szH = 104;
        var wh = measureW(hollowWord, szH, 700, SANS);
        if (wh > 840) szH = Math.max(66, Math.floor((szH * 840) / wh));
        var scH = 0.80 + 0.20 * p2;
        svg += '<g transform="translate(540,' + (348 + jDy).toFixed(1) + ') rotate(' + jRot.toFixed(2) + ') scale(' + scH.toFixed(3) + ')" opacity="' + easeOutCubic(Math.max(0, mAge - 0.08) / 0.16).toFixed(2) + '" filter="url(#sh)">'
          + '<text x="0" y="0" text-anchor="middle" font-family="' + SANS + '" font-size="' + szH + '" font-weight="700" letter-spacing="2" fill="rgba(255,255,255,0.08)" stroke="#FFFFFF" stroke-width="3.6" stroke-linejoin="round">' + esc(hollowWord) + '</text>'
          + '<path d="M ' + (Math.round(wh/2) + 22) + ' -58 l 8 -14 M ' + (Math.round(wh/2) + 34) + ' -38 l 14 -6 M ' + (-Math.round(wh/2) - 24) + ' -52 l -10 -12" stroke="#FFFFFF" stroke-width="3.2" stroke-linecap="round" fill="none"/>'
          + '</g>';
        capD = 'MIX:' + topPhrase + '/' + hollowWord + '@' + Math.round(scH * 30) + ':' + Math.round(jRot * 5);
      } else {
        var line = words.join(' ');
        var szA = 96;
        var wa = measureW(line, szA, 700, SANS);
        if (wa > 900) szA = Math.max(58, Math.floor((szA * 900) / wa));
        var scA = 0.84 + 0.16 * spring(mAge, 0.26);
        svg += '<g transform="translate(540,' + (286 + jDy).toFixed(1) + ') rotate(' + jRot.toFixed(2) + ') scale(' + scA.toFixed(3) + ')" opacity="' + p1.toFixed(2) + '" filter="url(#sh)">'
          + '<text x="0" y="0" text-anchor="middle" font-family="' + SANS + '" font-size="' + szA + '" font-weight="700" letter-spacing="2" fill="rgba(255,255,255,0.08)" stroke="#FFFFFF" stroke-width="3.6" stroke-linejoin="round">' + esc(line) + '</text>'
          + '<path d="M ' + (-Math.round(wa/2) - 18) + ' -52 q 6 -12 16 -8 M ' + (Math.round(wa/2) + 18) + ' -48 l 10 -10 M ' + (Math.round(wa/2) + 24) + ' -28 l 12 -2" stroke="#FFFFFF" stroke-width="3" stroke-linecap="round" fill="none"/>'
          + '</g>';
        capD = 'HOL:' + line + '@' + Math.round(scA * 30) + ':' + Math.round(jRot * 5);
      }
    }

    K.renderSvg(root, svg);
    return capD || 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 170, w: 920, h: 220 }]; };
})();
