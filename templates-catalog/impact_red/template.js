(function () {
  'use strict';
  var root = document.getElementById('stage');
  var K = window.ACSvgKit, C = window.ACCaption;
  var state = {};
  window.setData = function (fill) {
    state = fill || {};
  };

  // Keep short poster words on separate beats. Group longer headings
  // without discarding the end of the sentence.
  function posterLines(title) {
    var words = title.split(/\s+/);
    if (words.length === 1) return C.rows(title, 156, 850, K.POSTER);
    if (words.length <= 3) return words;
    var lines = K.wrapLines(title, 850, 146, 400, K.POSTER, 3);
    return lines.length === 1 ? C.rows(title, 176, 740, K.POSTER) : lines;
  }

  window.renderFrame = function (t) {
    var moment = window.ACTemplate.momentAt(state, t);
    var raw = K.cueText(moment, state.audience_language);
    var title = (state.title_lines || []).filter(Boolean).join(' ').trim().toUpperCase();
    var vars = state.vars || {};
    var color = /^#[a-f0-9]{6}$/i.test(vars.accent_color) && vars.accent_color;
    var accent = color || '#EF4444';
    var hookAccent = color || '#C81E1E';
    var fScale = ({S: 0.86, L: 1.15})[vars.font_scale] || 1;
    var svg = '<defs>'
      + '<radialGradient id="vg" cx="50%" cy="50%" r="65%"><stop offset="0%" stop-color="#000" stop-opacity="0.28"/><stop offset="100%" stop-color="#000" stop-opacity="0.58"/></radialGradient>'
      + '<linearGradient id="botSc" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.92"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000" flood-opacity="0.65"/></filter>'
      + '</defs>';

    // Match the FFmpeg blur interval in template.yaml.
    if (t < 1.35 && title) {
      var lines = posterLines(title);
      var fade = K.clamp01((1.35 - t) / 0.20);
      svg += '<rect width="1080" height="1920" fill="url(#vg)" opacity="' + fade + '"/>';
      var gap = Math.round(164 * fScale);
      lines.forEach(function (line, i) {
        var age = t - i * 0.10;
        if (age < 0) return;
        var scale = 0.80 + 0.20 * K.spring(age, 0.24);
        var red = lines.length === 1 || i === 1 || /\d/.test(line);
        var y = 969 + (i - (lines.length - 1) / 2) * gap;
        var cjk = /[\u3040-\u9fff]/.test(line);
        var size = Math.round((red ? (cjk ? 134 : 176) : 128) * fScale);
        svg += '<g transform="translate(540,' + y + ') scale(' + scale + ')" opacity="' +
          (K.easeOutCubic(age / 0.14) * fade) + '" filter="url(#sh)" letter-spacing="2">' +
          C.text(line, 0, 0, size, red ? hookAccent : '#FFFFFF', Math.max(640, 858 - line.length * 2),
            K.POSTER, cjk ? 800 : 400) + '</g>';
      });
    }

    // Keep the opening clear when the first cue can still be read after
    // the cut. Short cues and both tracks of a translation stay in sync.
    var defer = title && K.momentStart(moment) < 1.35 && K.momentEnd(moment) >= 1.95 &&
      !window.ACTemplate.sourceText(state, moment);
    if (raw && (!defer || t >= 1.35)) {
      svg += '<rect y="950" width="1080" height="970" fill="url(#botSc)"/>';
      var mAge = t - (defer ? 1.35 : K.momentStart(moment));
      var next;
      if (/[\u3040-\u9fff]/.test(raw)) {
        var main = window.ACWordBlock(raw, 'primary', 540, 1370 + 16*(1-K.easeOutQuint(mAge/.25)),
          840, 64*fScale, 85, '#FFF', K.SANS, 700, 'middle');
        svg += main.svg;
        next = main.next;
      } else {
        var block = kineticCaption(raw, mAge, fScale, accent);
        svg += '<g data-track="primary">' + block.svg + '</g>';
        next = block.next;
      }
      svg += window.ACWordBlock(window.ACTemplate.sourceText(state, moment), 'source',
        540, next, 816, 44, 56, '#FFF6EE', K.SANS, 500, 'middle').svg;
    }
    K.renderSvg(root, svg);
    return svg;
  };

  function kineticCaption(raw, mAge, fScale, accent) {
    var svg = '';
    var SANS = K.SANS, POSTER = K.POSTER;
    var words = raw.split(/\s+/).filter(Boolean);
    // A numbered instruction is not an emphasis on the ordinal. Keep
    // quantities such as 2.5x eligible, and keep a marker with the phrase.
    var start = words.length > 1 && /^(?:#\d+|\d+[.)、])$/.test(words[0]) ? 1 : 0;
    var focalIdx = start + K.pickFocalIndex(words.slice(start));
    function spec(word, i) {
      var focal = i === focalIdx;
      var txt = focal ? word.toUpperCase() : word;
      var fsz = Math.round((focal ? 82 : 59) * fScale);
      var fam = focal ? POSTER : SANS;
      var wt = focal ? 400 : 700;
      var tw = K.measureW(txt, fsz, wt, fam) + (focal ? 1.5 * txt.length : 0);
      return {txt: txt, isFoc: focal, fsz: fsz, fam: fam, wt: wt, tw: tw, idx: i};
    }
    var all = words.map(spec);
    function width(items) {
      return items.reduce(function (w, item) { return w + item.tw + 18; }, -18);
    }
    var full = width(all), best = full, cut = all.length;
    if (full > 840) {
      for (var k = 1+start; k < all.length; k++) {
        var max = Math.max(width(all.slice(0, k)), width(all.slice(k)));
        if (max < best) { best = max; cut = k; }
      }
    }
    var rows = cut < all.length ? [all.slice(0, cut), all.slice(cut)] : [all];
    var y0 = rows.length === 1 ? 1400 : 1342;
    var fit = Math.min(1, 840 / best);
    for (var r = 0; r < rows.length; r++) {
      var specs = rows[r];
      var xCur = -width(specs) / 2;
      var yLine = y0 + r * 99;
      svg += '<g transform="translate(540,' + yLine + ') scale(' + fit + ')">';
      for (var m = 0; m < specs.length; m++) {
        var sp = specs[m];
        var wage = Math.max(0, mAge - sp.idx * Math.min(0.055, 0.25 / words.length));
        var wp = K.easeOutQuint(wage / 0.22);
        var wsc = sp.isFoc ? (0.82 + 0.18 * K.spring(wage, 0.24)) : (0.94 + 0.06 * wp);
        var cx = xCur + sp.tw / 2;
        svg += '<g transform="translate(' + cx.toFixed(1) + ',' + ((1 - wp) * 14).toFixed(1) + ') scale(' + wsc.toFixed(3) + ')" opacity="' + wp.toFixed(2) + '">'
          + '<text x="0" y="0" text-anchor="middle" font-family="' + sp.fam + '" font-size="' + sp.fsz + '" font-weight="' + sp.wt + '" letter-spacing="' + (sp.isFoc ? '1.5' : '-0.5') + '" fill="' + (sp.isFoc ? K.esc(accent) : '#FFFFFF') + '" filter="url(#sh)">' + K.esc(sp.txt) + '</text></g>';
        xCur += sp.tw + 18;
      }
      svg += '</g>';
    }
    return {svg: svg, next: y0 + 99*(rows.length-1) + 85};
  }
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 80, y: 590, w: 920, h: 620},
      {slot: 'caption', x: 90, y: 1270, w: 900, h: 360}];
  };
})();
