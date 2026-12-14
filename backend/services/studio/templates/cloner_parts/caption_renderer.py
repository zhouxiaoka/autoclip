"""Static renderer embedded in each generated template, with no runtime dependencies."""

CAPTION_JS = r"""
    // Never import the reference author's words or stickers into the new transcript.
    function iconFor(text) {
      var themes = [
        [/\b(learn|learning|study|books?|education|read|school)\b|学习|读书|课堂/i, '📚'],
        [/\b(sunrise|morning|sunshine)\b|早晨|早上/i, '☀️'],
        [/\b(cash|money|dollars?|revenue|profit)\b|赚钱|收入/i, '💰'],
        [/\b(time|hours?|minutes?|deadline)\b|时间|分钟/i, '⏱️'],
        [/\b(ideas?|insight|solution)\b|灵感|想法/i, '💡'],
        [/\b(win|won|winner|victory)\b|胜利|夺冠/i, '🏆'],
        [/\b(fire|hot|viral)\b|爆火|火爆/i, '🔥'],
        [/\b(sleep|asleep|tired)\b|睡觉|睡眠/i, '💤'],
        [/\b(phones?|mobile|scrolling)\b|手机|刷屏/i, '📱'],
        [/\b(danger|warning|risk)\b|警告|风险/i, '⚠️']
      ];
      for (var j=0; j<themes.length; j++) if (themes[j][0].test(text)) return themes[j][1];
      return '';
    }
    function keyword(words, parts) {
      var marks = parts.map(function(p) { return (p.hl || (p.key ? p.s : '') || '').toLowerCase(); });
      var best = 0, chosen = -1;
      words.forEach(function(w,i) {
        var token = w.toLowerCase().replace(/^[.,!?;:]+|[.,!?;:]+$/g, '');
        if (!token) return;
        var explicit = marks.some(function(m) {return m && (m === token || token.indexOf(m) >= 0);});
        if (!explicit && /^(a|an|the|of|is|are|and|with|for|it|i|you|your|he|she|me|in|this|that|to|on|at|so|do|we|my|they|as|but|be|too|get|up|once|little|bit|what|how|when|if|or|not|的|了|是|在)$/i.test(token)) return;
        var score = explicit ? 10 : /[0-9%$]/.test(token) ? 6 : iconFor(token) ? 4 : 1;
        if (score > best) { best = score; chosen = i; }
      });
      return chosen;
    }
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
      var highlight = paint === 'highlight' ? keyword(chunks, moment.zh || []) : -1;
      var index = Math.max(0, (state.moments || []).indexOf(moment));
      var angle = CFG.angles.length ? CFG.angles[index % CFG.angles.length] : CFG.tilt;
      var sizes = chunks.map(function(_,i) { return i === highlight ? size * CFG.emphasisScale : size; });
      var widths = chunks.map(function (s,i) { return measureW(s, sizes[i], CFG.weight); });
      var gap = sep ? measureW(sep, size, CFG.weight) : 0;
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
      var leading = size * Math.max(1.14, CFG.emphasisScale + .07);
      var span = size * CFG.emphasisScale + (split < chunks.length ? leading : 0);
      var guard = widest + 2*CFG.stroke + size*.4 + span*Math.abs(Math.sin(angle*Math.PI/180));
      var scale = Math.min(ratio * pop, 1000/guard).toFixed(3);
      var rows = split < chunks.length ? [0, split, chunks.length] : [0, chunks.length];
      var box = paint === 'line_box' ? accent : paint === 'white_box' ? '#FFFFFF' :
                paint === 'black_box' ? '#111111' : '';

      parts.push('<g opacity="' + opacity.toFixed(3) + '" transform="translate(540,' +
        Math.round(1920 * CFG.captionY) + ') rotate(' + angle + ') scale(' + scale + ')">');
      if (box) {
        var bh = size*(paint === 'line_box' ? 1.12 : 1.7) + (rows.length-2)*leading;
        parts.push('<rect x="' + (-widest/2-size*.2) + '" y="' + (-bh/2) + '" width="' +
          (widest+size*.4) + '" height="' + bh + '" rx="' + Math.round(size*.2) + '" fill="' + box + '"/>');
      }
      if (CFG.emoji !== 'none') {
        var icon = iconFor(chunks.join(sep));
        var recent = (state.moments || []).slice(Math.max(0,index-8),index).some(function(prev) {
          return moment.t0 - prev.t0 < 1.5 && iconFor((prev.zh || []).map(function(p){return p.s;}).join(' '));
        });
        var dy = (CFG.emoji === 'above' ? -1 : 1) * (span/2 + 86);
        var center = CFG.captionY * 1920 + dy * scale;
        if (icon && !recent && center > 1040 && center < 1660) {
          parts.push('<text x="0" y="' + (dy+36) + '" text-anchor="middle" font-size="104" font-family="Apple Color Emoji,Segoe UI Emoji,Noto Color Emoji,sans-serif">' + icon + '</text>');
        }
      }
      for (var r = 0; r < rows.length - 1; r++) {
        var start = rows[r], end = rows[r+1];
        var w = widths.slice(start, end).reduce(function (a, b) { return a + b; }, 0) + gap * (end - start - 1);
        var x = -w / 2;
        var y = (r - (rows.length - 2) / 2) * leading;
        for (var i = start; i < end; i++) {
          var pill = paint === 'word_box' && active === i;
          if (pill) {
            parts.push('<rect x="' + (x-5) + '" y="' + (y-size*.52) + '" width="' +
              (widths[i]+10) + '" height="' + size*1.04 + '" rx="10" fill="' + accent + '"/>');
          }
          var ink = pill ? '#14151A' : paint === 'highlight' && i === highlight ? accent : CFG.textColor;
          var outline = pill || box || CFG.glow ? 0 : CFG.stroke * 2;
          var glow = CFG.glow ? ' style="filter:drop-shadow(0 0 ' + CFG.glow + 'px ' + CFG.textColor + ')"' : '';
          parts.push('<text x="' + x + '" y="' + (y+size*.35) + '" font-family="' + CFG.fontFamily +
            '" font-size="' + sizes[i] + '" font-weight="' + CFG.weight + '" fill="' + ink + '" stroke="#090909" stroke-width="' +
            outline + '" paint-order="stroke" stroke-linejoin="round"' + glow + '>' + esc(chunks[i]) + '</text>');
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
