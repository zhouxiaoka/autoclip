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
    var mIdx = momentIndex(t);

    var svg = '<defs><filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="6" stdDeviation="12" flood-color="#000" flood-opacity="0.72"/></filter></defs>';

    var capD = 'SHOUT_IDLE';
    if (raw) {
      var mAge = Math.max(0, t - momentStart(moment));
      var words = raw.toUpperCase().split(/\s+/).filter(Boolean);
      var fIdx = pickFocalIndex(words);
      var bigWord = (words[fIdx] || words[0]).replace(/[^A-Z0-9\-\?\!]/g, '') || words[0];

      var scBig = 0.78 + 0.22 * spring(mAge, 0.24);
      var pBar = easeOutQuint(Math.max(0, mAge - 0.05) / 0.22);

      // Dynamic giant pure-white word (strictly face-safe at y=1355!)
      var bsz = 136;
      var bw = measureW(bigWord, bsz, 400, POSTER);
      if (bw > 900) bsz = Math.max(76, Math.floor((bsz * 900) / bw));
      svg += '<g transform="translate(540,1360) scale(' + scBig.toFixed(3) + ')" opacity="' + easeOutCubic(mAge / 0.14).toFixed(2) + '" filter="url(#sh)">'
        + '<text x="0" y="0" text-anchor="middle" font-family="' + POSTER + '" font-size="' + bsz + '" letter-spacing="2" fill="#FFFFFF" stroke="#000000" stroke-width="6" paint-order="stroke">' + esc(bigWord) + '</text></g>';

      // Tight black subtitle bar right beneath it (y=1432)
      var fullLine = words.join(' ');
      var ssz = 36;
      var sw = measureW(fullLine, ssz, 700, SANS);
      if (sw > 840) ssz = Math.max(26, Math.floor((ssz * 840) / sw));
      sw = measureW(fullLine, ssz, 700, SANS);
      var pillW = Math.min(920, Math.round(sw + 44));
      svg += '<g transform="translate(540,' + (1436 + (1 - pBar) * 14).toFixed(1) + ')" opacity="' + pBar.toFixed(2) + '" filter="url(#sh)">'
        + '<rect x="' + (-pillW/2) + '" y="-32" width="' + pillW + '" height="64" rx="10" fill="#09090B" fill-opacity="0.92"/>'
        + '<text x="0" y="12" text-anchor="middle" font-family="' + SANS + '" font-size="' + ssz + '" font-weight="700" letter-spacing="1" fill="#FFFFFF">' + esc(fullLine) + '</text></g>';
      capD = 'W' + mIdx + ':' + bigWord + '@' + Math.round(scBig * 30);
    }

    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 1245, w: 920, h: 245 }]; };
})();
