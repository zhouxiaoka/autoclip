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
    var kicker = (state.kicker || '').trim();
    var titleText = (state.title_lines || []).join(' ').trim();

    var svg = '<defs>'
      + '<linearGradient id="bs" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.45"/></linearGradient>'
      + '<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="4" stdDeviation="11" flood-color="#000" flood-opacity="0.62"/></filter>'
      + '</defs>';

    svg += '<rect x="0" y="1180" width="1080" height="740" fill="url(#bs)"/>';

    // Subtle editorial header above head (y=190)
    if (kicker) {
      var kp = easeOutQuint(t / 0.45);
      svg += '<text x="540" y="196" text-anchor="middle" font-family="' + SANS + '" font-size="22" font-weight="500" letter-spacing="5" fill="#FFFFFF" fill-opacity="' + (0.78 * kp).toFixed(2) + '" filter="url(#soft)">' + esc(kicker.toUpperCase()) + '</text>';
    }

    var vars = state.vars || {};
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#FFFBEB';
    var fScale = ({ S: 0.86, M: 1.0, L: 1.15 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;

    // Opening / cover title in upper safe zone (y=240..320) when burn_cover_title supplies title_lines (#1039)
    var titleKey = '';
    if (titleText && t < 3.2) {
      var tin = easeOutQuint(t / 0.35);
      var tout = t > 2.6 ? (1 - clamp01((t - 2.6) / 0.6)) : 1;
      var topacity = tin * tout;
      if (topacity > 0.01) {
        var tMaxW = 880;
        var tSize = Math.round(52 * fScale);
        var rawTitleLines = (state.title_lines || []).map(function (s) { return String(s || '').trim(); }).filter(Boolean);
        var tLines = rawTitleLines.length > 1 ? rawTitleLines.slice(0, 2) : wrapLines(titleText, tMaxW, tSize, 600, PLAYFAIR, 2);
        if (!tLines.length) tLines = [titleText];
        var ty0 = kicker ? 252 : 216;
        for (var ti = 0; ti < tLines.length; ti++) {
          var tl = tLines[ti];
          var twTitle = measureW(tl, tSize, 600, PLAYFAIR, false);
          var tfs = twTitle > tMaxW ? Math.max(30, Math.floor(tSize * (tMaxW / twTitle))) : tSize;
          svg += '<text x="540" y="' + (ty0 + ti * Math.round(tfs * 1.24)) + '" text-anchor="middle" font-family="' + PLAYFAIR + '" font-size="' + tfs + '" font-weight="600" fill="' + accent + '" fill-opacity="' + topacity.toFixed(2) + '" filter="url(#soft)">' + esc(tl) + '</text>';
        }
        titleKey = titleText + ':' + Math.round(topacity * 20);
      }
    }

    // Silky word-by-word mixed typography in face-safe chest/lower-third (y=1330..1420)
    var capD = '';
    if (raw) {
      var mStart = K.momentStart(moment);
      var mAge = Math.max(0, t - mStart);
      var hasCjk = /[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]/.test(raw);
      var words = raw.split(/\s+/).filter(Boolean);
      var maxLineW = 900;
      if (hasCjk && words.length <= 2) {
        // CJK captions lack spaces; wrap cleanly into 1-2 balanced lines within 900px without 84px overflow.
        var cjkLines = [raw];
        var baseCjkSz = Math.round(50 * fScale);
        if (measureW(raw, baseCjkSz, 600, SANS, false) > maxLineW && raw.length >= 6) {
          var half = Math.ceil(raw.length / 2);
          cjkLines = [raw.slice(0, half), raw.slice(half)];
        }
        var cy0 = cjkLines.length === 1 ? 1385 : 1340;
        var cp = easeOutQuint(mAge / 0.28);
        var cdy = (1 - cp) * 14;
        for (var ci = 0; ci < cjkLines.length; ci++) {
          var cl = cjkLines[ci];
          var cw = measureW(cl, baseCjkSz, 600, SANS, false);
          var cfs = cw > maxLineW ? Math.max(32, Math.floor(baseCjkSz * (maxLineW / cw))) : baseCjkSz;
          svg += '<g transform="translate(540,' + (cy0 + ci * Math.round(cfs * 1.32) + cdy).toFixed(1) + ')" opacity="' + cp.toFixed(2) + '">'
            + '<text x="0" y="0" text-anchor="middle" font-family="' + SANS + '" font-size="' + cfs + '" font-weight="600" fill="#FFFFFF" fill-opacity="0.96" filter="url(#soft)">' + esc(cl) + '</text></g>';
        }
        capD = raw + ':' + Math.round(cp * 20);
      } else {
        var focalIdx = pickFocalIndex(words);
        var mid = words.length > 4 ? Math.ceil(words.length / 2) : words.length;
        var rowLists = words.length > 4 ? [words.slice(0, mid), words.slice(mid)] : [words];
        var y0 = rowLists.length === 1 ? 1385 : 1338;
        var wCounter = 0;
        var steps = [];

        for (var r = 0; r < rowLists.length; r++) {
          var rowW = rowLists[r];
          var totalW = 0, specs = [];
          for (var k = 0; k < rowW.length; k++) {
            var isFoc = (wCounter === focalIdx);
            // Normal words: clean smaller sans/serif; focal word: 1.55x larger Instrument Serif Italic!
            var fsz = Math.round((isFoc ? 84 : 46) * fScale);
            var fam = isFoc ? SERIF : SANS;
            var wt = isFoc ? 400 : 400;
            var tw = measureW(rowW[k], fsz, wt, fam, isFoc);
            specs.push({ txt: rowW[k], isFoc: isFoc, fsz: fsz, fam: fam, wt: wt, tw: tw, idx: wCounter });
            totalW += tw + (k > 0 ? 16 : 0);
            wCounter++;
          }
          var rowFit = totalW > maxLineW ? (maxLineW / totalW) : 1.0;
          var gap = 16 * rowFit;
          var fittedTotal = totalW * rowFit;
          var xCur = Math.round(540 - fittedTotal / 2);
          var yLine = y0 + r * Math.round(86 * fScale);
          for (var m = 0; m < specs.length; m++) {
            var sp = specs[m];
            var wage = Math.max(0, mAge - sp.idx * 0.065);
            var wp = easeOutQuint(wage / 0.34);
            var dy = (1 - wp) * 18;
            var sc = (sp.isFoc ? (0.90 + 0.10 * spring(wage, 0.32)) : (0.96 + 0.04 * wp)) * rowFit;
            var spW = sp.tw * rowFit;
            var cx = xCur + spW / 2;
            svg += '<g transform="translate(' + cx.toFixed(1) + ',' + (yLine + dy).toFixed(1) + ') scale(' + sc.toFixed(3) + ')" opacity="' + wp.toFixed(2) + '">'
              + '<text x="0" y="0" text-anchor="middle" font-family="' + sp.fam + '" font-style="' + (sp.isFoc ? 'italic' : 'normal') + '" font-size="' + sp.fsz + '" font-weight="' + sp.wt + '" letter-spacing="' + (sp.isFoc ? '0.8' : '0.2') + '" fill="' + (sp.isFoc ? accent : '#FFFFFF') + '" fill-opacity="' + (sp.isFoc ? '1' : '0.92') + '" filter="url(#soft)">' + esc(sp.txt) + '</text></g>';
            xCur += spW + gap;
            steps.push(Math.round(wp * 20));
          }
        }
        capD = raw + ':' + steps.join(',');
      }
    }

    K.renderSvg(root, svg);
    return (titleKey || capD) ? (titleKey + '|' + capD) : 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 90, y: 1270, w: 900, h: 190 }]; };
})();
