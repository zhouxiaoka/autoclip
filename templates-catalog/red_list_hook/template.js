(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, PLAYFAIR = K.PLAYFAIR;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines;
  var pickFocalIndex = K.pickFocalIndex;
  function momentIndex(t) { return K.momentIndex(state, t, true); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var mIdx = momentIndex(t);
    var titleLines = (state.title_lines || []).filter(Boolean);
    if (!titleLines.length) titleLines = ['5 Lessons That', 'Actually Work'];

    var svg = '<defs>'
      + '<linearGradient id="topSc" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0.62"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></linearGradient>'
      + '<linearGradient id="botSc" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.68"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="5" stdDeviation="10" flood-color="#000" flood-opacity="0.72"/></filter>'
      + '</defs>';

    svg += '<rect x="0" y="0" width="1080" height="380" fill="url(#topSc)"/>'
      + '<rect x="0" y="1180" width="1080" height="740" fill="url(#botSc)"/>';

    // Top persistent crisp 2-line white title above head
    for (var ti = 0; ti < Math.min(2, titleLines.length); ti++) {
      var tsz = ti === 0 ? 58 : 38;
      var tw = measureW(titleLines[ti], tsz, 700, SANS);
      if (tw > 880) tsz = Math.max(28, Math.floor((tsz * 880) / tw));
      svg += '<text x="540" y="' + (195 + ti * 58) + '" text-anchor="middle" font-family="' + SANS + '" font-size="' + tsz + '" font-weight="700" letter-spacing="-0.8" fill="#FFFFFF" filter="url(#sh)">' + esc(titleLines[ti]) + '</text>';
    }

    // Face-safe lower-third: Crimson #1/#2/#3 on left + crisp uppercase stacked text on right
    var capD = '';
    if (raw) {
      var mStart = (moment && moment.start) || 0;
      var mAge = Math.max(0, t - mStart);
      var numSc = 0.78 + 0.22 * spring(mAge, 0.24);
      var txtP = easeOutQuint(mAge / 0.24);
      var numMatch = raw.match(/^\s*#?(\d+)[\.\)\:\-]\s*/);
      var itemNum = '#' + (numMatch ? numMatch[1] : (mIdx + 1));
      var cleanRaw = numMatch ? raw.replace(/^\s*#?(\d+)[\.\)\:\-]\s*/, '') : raw;

      svg += '<g transform="translate(152,1368) scale(' + numSc.toFixed(3) + ')" filter="url(#sh)">'
        + '<text x="0" y="0" text-anchor="middle" font-family="' + POSTER + '" font-size="112" fill="#DC2626">' + itemNum + '</text></g>';

      var up = cleanRaw.toUpperCase();
      var lines = wrapLines(up, 690, 44, 700, SANS, 2);
      var y0 = lines.length === 1 ? 1352 : 1322;
      svg += '<g transform="translate(' + ((1 - txtP) * 24).toFixed(1) + ',0)" opacity="' + txtP.toFixed(2) + '" filter="url(#sh)">';
      for (var i = 0; i < lines.length; i++) {
        svg += '<text x="258" y="' + (y0 + i * 56) + '" font-family="' + SANS + '" font-size="44" font-weight="700" letter-spacing="0.5" fill="#FFFFFF">' + esc(lines[i]) + '</text>';
      }
      svg += '</g>';
      capD = itemNum + ':' + up + '@' + Math.round(numSc * 40);
    }

    K.renderSvg(root, svg);
    return capD || 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 90, y: 140, w: 900, h: 140 }, { slot: 'caption', x: 80, y: 1260, w: 920, h: 170 }]; };
})();
