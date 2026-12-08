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

    // Derive 3 step pill labels from title_lines (e.g. "STUFF · FOLD · VACUUM") or defaults
    var rawSteps = ((state.title_lines || []).join(' ') || 'STEP 1 · STEP 2 · STEP 3').split(/[·|,\/]+/).map(function (s) { return s.trim().toUpperCase(); }).filter(Boolean);
    var steps = rawSteps.length >= 3 ? rawSteps.slice(0, 3) : ['STEP 01', 'STEP 02', 'STEP 03'];
    var activeStep = Math.min(2, mIdx);

    var svg = '<defs>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="6" stdDeviation="10" flood-color="#000" flood-opacity="0.52"/></filter>'
      + '</defs>';

    // Top 3 step pills above head (y=210) — active step glows crimson red (#EF4444), exact #31 vibe!
    var pillXs = [230, 540, 850];
    for (var s = 0; s < 3; s++) {
      var lbl = steps[s];
      var isAct = (s === activeStep);
      var pw = Math.max(150, Math.min(250, Math.round(measureW(lbl, 30, 700, SANS) + 46)));
      var pFill = isAct ? '#EF4444' : '#18181B';
      var pOp = isAct ? '0.96' : '0.78';
      var pSc = isAct ? (0.94 + 0.06 * spring(Math.max(0, t - ((moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0)), 0.22)) : 1.0;
      svg += '<g transform="translate(' + pillXs[s] + ',216) scale(' + pSc.toFixed(3) + ')" filter="url(#sh)">'
        + '<rect x="' + (-pw/2) + '" y="-30" width="' + pw + '" height="60" rx="12" fill="' + pFill + '" fill-opacity="' + pOp + '" stroke="rgba(255,255,255,0.22)" stroke-width="1.5"/>'
        + '<text x="0" y="10" text-anchor="middle" font-family="' + SANS + '" font-size="30" font-weight="700" letter-spacing="1" fill="#FFFFFF">' + esc(lbl) + '</text></g>';
    }

    // Bottom face-safe WORD-BY-WORD DARK CHARCOAL STICKER TILES (exact #31 "[STUFF] [THEM] [IN]"!)
    var capD = 'ST:' + activeStep;
    if (raw) {
      var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
      var mAge = Math.max(0, t - mStart);
      var words = raw.toUpperCase().split(/\s+/).filter(Boolean).slice(0, 6);
      // Split into 1 or 2 clean rows of sticker tiles
      var rows = words.length <= 3 ? [words] : [words.slice(0, Math.ceil(words.length / 2)), words.slice(Math.ceil(words.length / 2))];
      var yStart = rows.length === 1 ? 1420 : 1372;
      var globalIdx = 0;
      var sigs = [];
      for (var r = 0; r < rows.length; r++) {
        var rWords = rows[r];
        var tileWidths = rWords.map(function (w) { return Math.round(measureW(w, 46, 700, SANS) + 38); });
        var gap = 14;
        var totalW = tileWidths.reduce(function (a, b) { return a + b; }, 0) + gap * (rWords.length - 1);
        var xCur = Math.round(540 - totalW / 2);
        var yRow = yStart + r * 86;
        for (var k = 0; k < rWords.length; k++) {
          var w = rWords[k];
          var tw = tileWidths[k];
          var wAge = mAge - globalIdx * 0.065;
          if (wAge > 0) {
            var sc = 0.72 + 0.28 * spring(wAge, 0.24);
            var isKey = (globalIdx === words.length - 1);
            var bg = isKey ? '#EF4444' : '#18181B';
            var cx = xCur + tw / 2;
            svg += '<g transform="translate(' + cx.toFixed(1) + ',' + yRow + ') scale(' + sc.toFixed(3) + ')" filter="url(#sh)">'
              + '<rect x="' + (-tw/2).toFixed(1) + '" y="-36" width="' + tw + '" height="72" rx="12" fill="' + bg + '" fill-opacity="0.92" stroke="rgba(255,255,255,0.18)" stroke-width="1.5"/>'
              + '<text x="0" y="16" text-anchor="middle" font-family="' + SANS + '" font-size="46" font-weight="700" letter-spacing="0.8" fill="#FFFFFF">' + esc(w) + '</text></g>';
            sigs.push(globalIdx + ':' + Math.round(sc * 20));
          }
          xCur += tw + gap;
          globalIdx++;
        }
      }
      capD += '|' + raw + '@' + sigs.join(',');
    }

    K.renderSvg(root, svg);
    return capD || 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 100, y: 180, w: 880, h: 72 }, { slot: 'caption', x: 80, y: 1320, w: 920, h: 190 }]; };
})();
