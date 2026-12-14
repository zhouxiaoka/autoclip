"""Static renderer embedded in each generated template, with no runtime dependencies."""

CAPTION_JS = r"""
    var moment = window.ACTemplate.momentAt(state, t);
    var chunks = M.chunkCaption(moment, lang, 4);
    if (chunks.length) {
      if (CFG.uppercase) chunks = chunks.map(function (s) { return s.toUpperCase(); });
      var age = t - moment.t0;
      var prog = M.clamp01(age / Math.max(0.2, moment.t1 - moment.t0));
      var active = M.staggerIndex(chunks.length, prog);
      var paint = CFG.captionPaint;
      var sep = lang === 'en' ? ' ' : '';
      var size = Math.round(CFG.captionPx * fScale);
      var widths = chunks.map(function (s) { return measureW(s, size, 900); });
      var gap = sep ? measureW(sep, size, 900) : 0;
      var total = widths.reduce(function (a, b) { return a + b; }, 0) + gap * (chunks.length - 1);
      var maxW = 1080 * CFG.captionWidth;
      var split = chunks.length;
      var widest = total;
      if (total > maxW && CFG.captionRows === 2) {
        var left = 0;
        for (var k = 1; k < chunks.length; k++) {
          left += widths[k-1] + (k === 1 ? 0 : gap);
          var longest = Math.max(left, total - left - gap);
          if (longest < widest) { split = k; widest = longest; }
        }
      }
      var ratio = Math.min(1, maxW / widest);
      var pop = CFG.captionMotion === 'spring_pop' ? (0.86 + 0.14 * M.springPop(age, 0.24))
              : CFG.captionMotion === 'kinetic_slam' ? M.kineticSlam(age, 0.2).scale : 1;
      var opacity = CFG.captionMotion === 'blur_in' ? M.blurIn(age, 0.24).opacity : 1;
      var scale = (ratio * pop).toFixed(3);
      var rows = split < chunks.length ? [0, split, chunks.length] : [0, chunks.length];
      var box = paint === 'line_box' ? accent : paint === 'white_box' ? '#FFFFFF' :
                paint === 'black_box' ? '#111111' : '';
      var highlight = widths.indexOf(Math.max.apply(null, widths));
      parts.push('<g opacity="' + opacity.toFixed(3) + '" transform="translate(540,' +
        Math.round(1920 * CFG.captionY) + ') rotate(' + CFG.tilt + ') scale(' + scale + ')">');
      for (var r = 0; r < rows.length - 1; r++) {
        var start = rows[r], end = rows[r+1];
        var w = widths.slice(start, end).reduce(function (a, b) { return a + b; }, 0) + gap * (end - start - 1);
        var x = -w / 2;
        var y = (r - (rows.length - 2) / 2) * size * 1.06;
        if (box) {
          var corner = paint === 'line_box' ? 0 : size * .23;
          parts.push('<rect x="' + (x-size*.19) + '" y="' + (y-size*.55) + '" width="' +
            (w+size*.38) + '" height="' + (size*1.1) + '" rx="' + corner + '" fill="' + box + '"/>');
        }
        for (var i = start; i < end; i++) {
          var pill = paint === 'word_box' && active === i;
          if (pill) {
            parts.push('<rect x="' + (x-5) + '" y="' + (y-size*.52) + '" width="' +
              (widths[i]+10) + '" height="' + size*1.04 + '" rx="10" fill="' + accent + '"/>');
          }
          var ink = pill ? '#14151A' : paint === 'highlight' && i === highlight ? accent : CFG.textColor;
          var outline = pill || box ? 0 : CFG.stroke * 2;
          parts.push('<text x="' + x + '" y="' + (y+size*.35) + '" font-family="' + CFG.fontFamily +
            '" font-size="' + size + '" font-weight="900" fill="' + ink + '" stroke="#090909" stroke-width="' +
            outline + '" paint-order="stroke" stroke-linejoin="round">' + esc(chunks[i]) + '</text>');
          x += widths[i] + gap;
        }
      }
      parts.push('</g>');
    }
    parts.push('</svg>');
    var svg = parts.join('');
    root.innerHTML = svg;
    // The capture pipeline reuses identical adjacent frames. Include animation state.
    return svg;
"""
