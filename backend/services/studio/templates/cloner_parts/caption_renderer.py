"""Static renderer embedded in each generated template, with no runtime dependencies.

Driven by the 7-axis orthogonal ``CFG.spec`` IR (font, fill, stroke, glow,
backdrop, geometry, motion) and adaptive across both 9:16 portrait and 16:9
landscape canvases.
"""

CAPTION_JS = r"""
    function pickEmphasisIndex(words, parts) {
      var marks = parts.map(function (p) { return (p.hl || (p.key ? p.s : '') || '').toLowerCase(); });
      var best = 0, chosen = -1;
      words.forEach(function (w, i) {
        var token = w.toLowerCase().replace(/^[.,!?;:]+|[.,!?;:]+$/g, '');
        if (!token) return;
        var explicit = marks.some(function (m) { return m && (m === token || token.indexOf(m) >= 0); });
        if (!explicit && /^(a|an|the|of|is|are|and|with|for|it|i|you|your|he|she|me|in|this|that|to|on|at|so|do|we|my|they|as|but|be|too|get|up|once|little|bit|what|how|when|if|or|not|的|了|是|在)$/i.test(token)) return;
        var score = explicit ? 10 : /[0-9%$]/.test(token) ? 6 : 1;
        if (score > best) { best = score; chosen = i; }
      });
      return chosen;
    }

    var spec = CFG.spec;
    var moment = window.ACTemplate.momentAt(state, t);
    var binding = moment && moment.binding;
    var chunks = binding ? binding.chunks : M.chunkCaption(moment, lang, 4);
    if (chunks.length) {
      if (spec.fill.uppercase) chunks = chunks.map(function (s) { return s.toUpperCase(); });
      var mStart = (moment.t0 != null ? moment.t0 : moment.start) || 0;
      var mEnd = (moment.t1 != null ? moment.t1 : moment.end) || (mStart + 2.0);
      var age = Math.max(0, t - mStart);
      var prog = M.clamp01(age / Math.max(0.2, mEnd - mStart));
      var active = binding && binding.starts ? Math.max(0,binding.starts.filter(function(at){return at<=t;}).length-1)
        : M.staggerIndex(chunks.length, prog);
      var sep = lang === 'en' || (binding && binding.spaces) ? ' ' : '';
      var size = Math.round(spec.font.size_px * fScale);
      var emphasisMode = spec.motion.emphasis_mode;
      var highlight = emphasisMode === 'word_color' ? (binding ? binding.focus : pickEmphasisIndex(chunks, moment.zh || [])) : -1;
      var highlightEnd = binding && binding.focus_end || highlight + 1;
      function emphasized(i) { return highlight >= 0 && i >= highlight && i < highlightEnd; }
      var index = Math.max(0, (state.moments || []).indexOf(moment));
      var angle = 0;
      if (spec.geometry.angle_pattern === 'alternating' && spec.geometry.angles.length) {
        angle = spec.geometry.angles[index % spec.geometry.angles.length];
      } else if (spec.geometry.angle_pattern === 'fixed') {
        angle = spec.geometry.angles.length ? spec.geometry.angles[0] : spec.geometry.tilt_deg;
      }
      var sizes = chunks.map(function (_, i) {
        return emphasized(i) ? size * spec.motion.emphasis_scale : size;
      });
      var widths = chunks.map(function (s, i) { return measureW(s, sizes[i], spec.font.weight); });
      var gap = sep ? measureW(sep, size, spec.font.weight) : 0;
      var total = widths.reduce(function (a, b) { return a + b; }, 0) + gap * (chunks.length - 1);
      var maxW = W * spec.geometry.max_width_ratio;
      var split = chunks.length;
      var widest = total;
      if (total > maxW && spec.geometry.max_rows === 2) {
        var left = 0;
        for (var k = 1; k < chunks.length; k++) {
          left += widths[k - 1] + (k === 1 ? 0 : gap);
          var longest = Math.max(left, total - left - gap);
          if (longest < widest) { split = k; widest = longest; }
        }
      }
      var ratio = Math.min(1, maxW / Math.max(1, widest));
      var entry = spec.motion.entry;
      var pop = entry === 'pop' ? (0.86 + 0.14 * M.springPop(age, 0.24))
              : entry === 'slam' ? M.kineticSlam(age, 0.2).scale : 1;
      var curve = spec.motion.curve;
      if (curve && curve.length >= 2) {
        var ms = age*1000;
        var idx = 1;
        while (idx < curve.length - 1 && curve[idx].ms < ms) idx++;
        var a = curve[idx-1], b = curve[idx];
        var f = M.clamp01((ms-a.ms)/(b.ms-a.ms));
        pop = a.scale + (b.scale-a.scale)*f;
        angle += a.rotation + (b.rotation-a.rotation)*f;
      }
      var opacity = entry === 'blur_in' ? M.blurIn(age, 0.24).opacity
                  : entry === 'fade' ? M.clamp01(age / 0.18) : 1;
      var leading = size * spec.geometry.line_height;
      var span = size * spec.motion.emphasis_scale + (split < chunks.length ? leading : 0);
      var guard = widest + 2 * spec.stroke.width_px + size * (spec.backdrop.pad_x * 2) +
                  span * Math.abs(Math.sin(angle * Math.PI / 180));
      var safeW = W - 80;
      var scale = Math.min(ratio * pop, safeW / Math.max(1, guard)).toFixed(3);
      var rows = split < chunks.length ? [0, split, chunks.length] : [0, chunks.length];
      var bgMode = spec.backdrop.mode;
      var background = spec.backdrop.follow_accent ? accent : (spec.backdrop.color || accent);
      var boxColor = bgMode === 'line' ? background : (bgMode === 'card' ? spec.backdrop.color : '');
      var centerX = Math.round(W/2);
      if (alignCaption !== 'center') {
        var inset = Math.max(W*0.06 + widest*scale/2, guard*scale/2 + 24);
        centerX = alignCaption === 'left' ? inset : W-inset;
      }
      var centerY = Math.max(span*scale/2+20,Math.min(H-span*scale/2-20,Math.round(H * anchorY)));

      parts.push('<g opacity="' + opacity.toFixed(3) + '" transform="translate(' + centerX + ',' +
        centerY + ') rotate(' + angle + ') scale(' + scale + ')">');
      if (boxColor) {
        var bh = size * (1 + spec.backdrop.pad_y * 2) + (rows.length - 2) * leading;
        var padX = size * spec.backdrop.pad_x;
        var rx = spec.backdrop.radius_px || Math.round(size * 0.2);
        parts.push('<rect x="' + (-widest / 2 - padX) + '" y="' + (-bh / 2) + '" width="' +
          (widest + padX * 2) + '" height="' + bh + '" rx="' + rx + '" fill="' + boxColor + '"/>');
      }
      // Generic data-driven emoji only when explicitly provided by moment.emoji (no hardcoded word rules).
      if (CFG.emoji !== 'none' && moment.emoji) {
        var dy = (CFG.emoji === 'above' ? -1 : 1) * (span / 2 + 86);
        var eCenter = centerY + dy * Number(scale);
        if (eCenter > H * 0.12 && eCenter < H * 0.90) {
          parts.push('<text x="0" y="' + (dy + 36) + '" text-anchor="middle" font-size="104" font-family="Apple Color Emoji,Segoe UI Emoji,Noto Color Emoji,sans-serif">' + esc(moment.emoji) + '</text>');
        }
      }
      for (var r = 0; r < rows.length - 1; r++) {
        var start = rows[r], end = rows[r + 1];
        var w = widths.slice(start, end).reduce(function (a, b) { return a + b; }, 0) + gap * (end - start - 1);
        var x = alignCaption === 'left' ? -widest/2 :
                alignCaption === 'right' ? widest/2-w : -w/2;
        var y = (r - (rows.length - 2) / 2) * leading;
        for (var i = start; i < end; i++) {
          var pill = (bgMode === 'word' || emphasisMode === 'word_box') && active === i;
          if (pill) {
            parts.push('<rect x="' + (x - 5) + '" y="' + (y - size * 0.52) + '" width="' +
              (widths[i] + 10) + '" height="' + (size * 1.04) + '" rx="' + (spec.backdrop.radius_px || 10) + '" fill="' + background + '"/>');
          }
          var ink = pill ? '#14151A' : (emphasisMode === 'word_color' && emphasized(i) ? accent : spec.fill.text_color);
          var outline = pill || boxColor ? 0 : spec.stroke.width_px * 2;
          var glowAttr = '';
          if (spec.glow.enabled && spec.glow.radius_px > 0 && spec.glow.strength > 0) {
            var gc = spec.glow.color || spec.fill.text_color;
            var gr = parseInt(gc.slice(1, 3), 16); if (isNaN(gr)) gr = 255;
            var gg = parseInt(gc.slice(3, 5), 16); if (isNaN(gg)) gg = 255;
            var gb = parseInt(gc.slice(5, 7), 16); if (isNaN(gb)) gb = 255;
            var alpha = Math.min(1, spec.glow.strength).toFixed(2);
            var glowRgba = 'rgba(' + gr + ',' + gg + ',' + gb + ',' + alpha + ')';
            var shadow = 'drop-shadow(0 0 ' + spec.glow.radius_px + 'px ' + glowRgba + ')';
            if (spec.glow.strength > 1.0) {
              var outerA = Math.min(1, spec.glow.strength - 1.0).toFixed(2);
              shadow += ' drop-shadow(0 0 ' + Math.round(spec.glow.radius_px * 1.6) + 'px rgba(' + gr + ',' + gg + ',' + gb + ',' + outerA + '))';
            }
            glowAttr = ' style="filter:' + shadow + '"';
          }
          parts.push('<text x="' + x + '" y="' + (y + size * 0.35) + '" font-family="' + CFG.fontFamily +
            '" font-size="' + sizes[i] + '" font-weight="' + spec.font.weight + '" fill="' + ink +
            '" stroke="' + spec.stroke.color + '" stroke-width="' + outline +
            '" paint-order="stroke" stroke-linejoin="round"' + glowAttr + '>' + esc(chunks[i]) + '</text>');
          x += widths[i] + gap;
        }
      }
      parts.push('</g>');
    }
    parts.push('</svg>');
    var svg = parts.join('');
    root.innerHTML = svg;
    // The capture pipeline reuses identical adjacent frames. Include full animation state.
    return svg;
"""
