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
    var activeTier = Math.min(2, mIdx % 3);

    var tiers = [
      { label: 'HURTS', col: '#EF4444' },
      { label: 'NO EFFECT', col: '#A1A1AA' },
      { label: 'PROVEN', col: '#22C55E' }
    ];

    var svg = '<defs><filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="6" stdDeviation="12" flood-color="#000" flood-opacity="0.58"/></filter></defs>';

    // Top 3-tier verdict bar (y=175..265) above speaker's head
    var title = ((state.title_lines || [])[0] || 'TESTED VERDICT').toUpperCase();
    svg += '<g transform="translate(540,218)" filter="url(#sh)">'
      + '<rect x="-420" y="-58" width="840" height="116" rx="22" fill="#0F1117" fill-opacity="0.86" stroke="rgba(255,255,255,0.16)" stroke-width="2"/>'
      + '<text x="0" y="-22" text-anchor="middle" font-family="' + SANS + '" font-size="22" font-weight="700" letter-spacing="2.5" fill="#9CA3AF">' + esc(title) + '</text>';
    var xs = [-265, 0, 265];
    for (var ti = 0; ti < 3; ti++) {
      var act = (ti === activeTier);
      var fill = act ? tiers[ti].col : '#1F2430';
      var tCol = act ? '#09090B' : '#71717A';
      var sc = act ? (0.94 + 0.06 * spring(Math.max(0, t - momentStart(moment)), 0.22)) : 1.0;
      svg += '<g transform="translate(' + xs[ti] + ',22) scale(' + sc.toFixed(3) + ')">'
        + '<rect x="-118" y="-24" width="236" height="48" rx="12" fill="' + fill + '"/>'
        + '<text x="0" y="9" text-anchor="middle" font-family="' + SANS + '" font-size="24" font-weight="700" letter-spacing="1.2" fill="' + tCol + '">' + tiers[ti].label + '</text></g>';
    }
    svg += '</g>';

    var capD = 'V:' + activeTier;
    if (raw) {
      var mAge = Math.max(0, t - momentStart(moment));
      var sp = 0.90 + 0.10 * spring(mAge, 0.22);
      var lines = wrapLines(raw, 880, 58, 700, SANS, 2);
      var y0 = lines.length === 1 ? 1420 : 1385;
      svg += '<g transform="translate(540,' + y0 + ') scale(' + sp.toFixed(3) + ')">';
      for (var i = 0; i < lines.length; i++) {
        svg += '<text x="0" y="' + (i * 72) + '" text-anchor="middle" font-family="' + SANS + '" font-size="58" font-weight="700" letter-spacing="-0.6" fill="#FFFFFF" stroke="#000000" stroke-width="10" paint-order="stroke" stroke-linejoin="round">' + esc(lines[i]) + '</text>';
      }
      svg += '</g>';
      capD += '|' + raw + '@' + Math.round(sp * 30);
    }

    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 120, y: 160, w: 840, h: 116 }, { slot: 'caption', x: 90, y: 1330, w: 900, h: 160 }]; };
})();
