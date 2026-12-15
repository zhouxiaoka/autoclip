/**
 * Static caption renderer embedded in each synthesized Style Clone template.
 * Driven by the 7-axis orthogonal `CFG.spec` IR and adaptive across 9:16 & 16:9.
 * Standalone JS asset syntax-checked in CI via `node --check`.
 */
/* exported renderStyleCaption */
function renderStyleCaption(ctx) {
  var CFG = ctx.CFG;
  var state = ctx.state;
  var root = ctx.root;
  var t = ctx.t;
  var lang = ctx.lang;
  var accent = ctx.accent;
  var fScale = ctx.fScale;
  var W = ctx.W;
  var H = ctx.H;
  var parts = ctx.parts;
  var esc = ctx.esc;
  var M = ctx.M;
  var measureW = ctx.measureW;
  var alignCaption = ctx.alignCaption;
  var anchorY = ctx.anchorY;
  var hold = ctx.hold;
  var occupied = ctx.occupied;

  function legibleInk(ink, plate) {
    if (!plate) return ink;
    function luminance(hex) {
      var c = [1, 3, 5].map(function (i) {
        var v = parseInt(hex.slice(i, i + 2), 16) / 255;
        return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    }
    // Avoid invisible ink on solid cards, without rewriting saved colors.
    var a = luminance(ink), b = luminance(plate);
    if ((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) < 1.5) {
      return b > 0.18 ? '#14151A' : '#FFFFFF';
    }
    return ink;
  }
  function pickEmphasisIndex(words, momentParts) {
    var marks = momentParts.map(function (p) { return (p.hl || (p.key ? p.s : '') || '').toLowerCase(); });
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
    var active = binding && binding.starts && binding.starts.length === chunks.length
      ? Math.max(0, binding.starts.filter(function (at) { return at <= t; }).length - 1)
      : M.staggerIndex(chunks.length, prog);
    var sep = lang === 'en' || (binding && binding.spaces) ? ' ' : '';
    var size = Math.round(spec.font.size_px * fScale);
    var emphasisMode = spec.motion.emphasis_mode;
    var highlight = (emphasisMode === 'word_color' || spec.motion.focus_font ||
      spec.motion.focus_weight || spec.motion.focus_italic != null || spec.motion.focus_pop_ms)
      ? (binding ? binding.focus : pickEmphasisIndex(chunks, moment.zh || [])) : -1;
    var highlightEnd = (binding && binding.focus_end) || (highlight + 1);
    function emphasized(i) { return highlight >= 0 && i >= highlight && i < highlightEnd; }
    var index = Math.max(0, (state.moments || []).indexOf(moment));
    var palette = spec.fill.accent_cycle || [];
    var usePalette = palette.length && String(accent).toUpperCase() === spec.fill.accent_color.toUpperCase();
    if (usePalette) {
      accent = palette[index % palette.length];
    }
    var angle = 0;
    if (spec.geometry.angle_pattern === 'alternating' && spec.geometry.angles.length) {
      angle = spec.geometry.angles[index % spec.geometry.angles.length];
    } else if (spec.geometry.angle_pattern === 'fixed') {
      angle = spec.geometry.angles.length ? spec.geometry.angles[0] : spec.geometry.tilt_deg;
    }
    var sizes = chunks.map(function (_, i) {
      return emphasized(i) ? size * spec.motion.emphasis_scale : size;
    });
    function familyAt(i) {
      var alt = spec.motion.focus_font;
      if (!alt || !emphasized(i)) return CFG.fontFamily;
      return alt === 'serif' ? 'Georgia,Songti SC,serif' : alt === 'mono' ? 'monospace' : 'Arial,PingFang SC,sans-serif';
    }
    function weightAt(i) {
      return (emphasized(i) && spec.motion.focus_weight) || spec.font.weight;
    }
    function italicAt(i) {
      return emphasized(i) && spec.motion.focus_italic != null ? spec.motion.focus_italic : spec.font.italic;
    }
    var widths = chunks.map(function (s, i) { return measureW(s, sizes[i], weightAt(i), familyAt(i), italicAt(i)); });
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
    var trackRow = usePalette && spec.fill.follow_row && spec.geometry.max_rows === 2 &&
      emphasisMode === 'word_color' && chunks.length >= 3;
    if (trackRow && split === chunks.length) {
      split = Math.ceil(chunks.length / 2);
      var firstWidth = widths.slice(0, split).reduce(function (a, b) { return a + b; }, 0) + gap * (split - 1);
      widest = Math.max(firstWidth, total - firstWidth - gap);
    }
    var ratio = Math.min(1, maxW / Math.max(1, widest));
    var entry = spec.motion.entry;
    var pop = entry === 'pop' ? (0.86 + 0.14 * M.springPop(age, 0.24))
      : entry === 'slam' ? M.kineticSlam(age, 0.2).scale : 1;
    var curve = spec.motion.curve;
    if (curve && curve.length >= 2) {
      var ms = age * 1000;
      var idx = 1;
      while (idx < curve.length - 1 && curve[idx].ms < ms) idx++;
      var a = curve[idx - 1], b = curve[idx];
      var f = M.clamp01((ms - a.ms) / (b.ms - a.ms));
      pop = a.scale + (b.scale - a.scale) * f;
      angle += a.rotation + (b.rotation - a.rotation) * f;
    } else if (spec.motion.tilt_delta_deg) {
      angle += spec.motion.tilt_delta_deg * Math.pow(1 - M.clamp01(age / 0.2), 2);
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
    var centerX = Math.round(W / 2);
    if (alignCaption !== 'center') {
      var inset = Math.max(W * 0.06 + widest * scale / 2, guard * scale / 2 + 24);
      centerX = alignCaption === 'left' ? inset : W - inset;
    }
    // Rotating a wide line projects part of its width onto the vertical axis.
    // Keep the anchor stable through a pop by reserving its peak, not its current size.
    var projected = widest * Math.abs(Math.sin(angle * Math.PI / 180));
    var peak = Math.max(Number(scale), ratio * (entry === 'slam' ? 1.32 : 1));
    var extent = (span / 2 + projected / 2 + size * 0.36 + spec.stroke.width_px) * peak + 12;
    var centerY = Math.max(extent, Math.min(H - extent, Math.round(H * anchorY)));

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
      var sides = spec.motion.emoji_sides || [];
      var side = CFG.emoji;
      if (sides.length) {
        var eventIndex = -1;
        for (var j = 0; j <= index; j++) {
          var current = state.moments[j], prior = state.moments[j - 1];
          if (current.emoji && !(prior && prior.emoji === current.emoji &&
              Math.abs(prior.t1 - current.t0) < 0.05)) eventIndex++;
        }
        side = sides[Math.max(0, eventIndex) % sides.length];
      }
      var iconSize = spec.motion.emoji_height ? Math.max(56, Math.min(172, Math.round(H * spec.motion.emoji_height))) : 116;
      var dy = (side === 'above' ? -1 : 1) * (span / 2 + iconSize / 2 + 28);
      var eCenter = centerY + dy * Number(scale);
      // The first band belongs to the caption itself. Prefer the learned
      // side, but keep the icon clear of independently placed headings.
      function iconFits(y) {
        var radius = iconSize * 0.72 * peak;
        return y > Math.max(radius, H * 0.1) && y < H - Math.max(radius, H * 0.1) &&
          occupied.slice(1).every(function (b) { return y + radius <= b[0] || y - radius >= b[1]; });
      }
      if (!iconFits(eCenter) && iconFits(centerY - dy * Number(scale))) {
        dy = -dy;
        eCenter = centerY + dy * Number(scale);
      }
      var previous = index && state.moments[index - 1];
      var held = previous && previous.emoji === moment.emoji && Math.abs(previous.t1 - mStart) < 0.05;
      var delay = Math.min(spec.motion.emoji_delay_ms / 1000, (mEnd - mStart) * 0.55);
      var elapsed = age - delay;
      if ((!hold || iconFits(eCenter)) && (held || elapsed >= 0) && eCenter > iconSize * scale / 2 && eCenter < H - iconSize * scale / 2) {
        var phase = held || !spec.motion.emoji_pop_ms ? 1 : M.clamp01(elapsed * 1000 / spec.motion.emoji_pop_ms);
        var zoom = 1 - 0.35 * (1 - phase) + 0.25 * Math.sin(Math.PI * phase);
        parts.push('<g data-emoji="1" transform="translate(0 ' + dy + ') scale(' + zoom.toFixed(3) + ') translate(0 ' + (-dy) + ')">');
        parts.push('<text x="0" y="' + (dy + Math.round(iconSize * 0.31)) + '" text-anchor="middle" font-size="' + iconSize + '" style="filter:drop-shadow(0 0 2px white) drop-shadow(0 0 3px white) drop-shadow(0 3px 5px rgba(0,0,0,0.65))" font-family="Apple Color Emoji,Segoe UI Emoji,Noto Color Emoji,sans-serif">' + esc(moment.emoji) + '</text></g>');
      }
    }
    for (var r = 0; r < rows.length - 1; r++) {
      var start = rows[r], end = rows[r + 1];
      var w = widths.slice(start, end).reduce(function (a, b) { return a + b; }, 0) + gap * (end - start - 1);
      var x = alignCaption === 'left' ? -widest / 2 :
        alignCaption === 'right' ? widest / 2 - w : -w / 2;
      var y = (r - (rows.length - 2) / 2) * leading;
      for (var i = start; i < end; i++) {
        var pill = (bgMode === 'word' || emphasisMode === 'word_box') && active === i;
        if (pill) {
          parts.push('<rect x="' + (x - 5) + '" y="' + (y - size * 0.52) + '" width="' +
            (widths[i] + 10) + '" height="' + (size * 1.04) + '" rx="' + (spec.backdrop.radius_px || 10) + '" fill="' + background + '"/>');
        }
        var ink = pill ? '#14151A' : (emphasisMode === 'word_color' && emphasized(i) ? accent : spec.fill.text_color);
        if (trackRow) {
          var activeRow = active < split ? 0 : 1;
          ink = activeRow === r ? palette[(index + activeRow) % palette.length] : spec.fill.text_color;
        }
        ink = legibleInk(ink, pill ? background : boxColor);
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
        var transform = '';
        var popMs = (emphasized(i) && spec.motion.focus_pop_ms) || spec.motion.word_pop_ms;
        if (popMs && active === i) {
          var onset = binding && binding.starts && binding.starts.length === chunks.length
            ? binding.starts[i] : mStart + i * (mEnd - mStart) / chunks.length;
          var pulse = Math.sin(Math.PI * M.clamp01((t - onset) * 1000 / popMs));
          if (pulse > 0.001) {
            var cx = x + widths[i] / 2;
            var sx = 1 + Math.min(0.08, gap * 0.8 / Math.max(1, widths[i])) * pulse;
            transform = ' transform="translate(' + cx + ' ' + y + ') scale(' + sx.toFixed(3) + ' ' + (1 + 0.14 * pulse).toFixed(3) + ') translate(' + (-cx) + ' ' + (-y) + ')"';
          }
        }
        parts.push('<text x="' + x + '" y="' + (y + size * 0.35) + '" font-family="' + familyAt(i) +
          '" font-style="' + (italicAt(i) ? 'italic' : 'normal') + '" font-size="' + sizes[i] + '" font-weight="' + weightAt(i) + '" fill="' + ink +
          '" stroke="' + spec.stroke.color + '" stroke-width="' + outline +
          '" paint-order="stroke" stroke-linejoin="round"' + glowAttr + transform + '>' + esc(chunks[i]) + '</text>');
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
}
