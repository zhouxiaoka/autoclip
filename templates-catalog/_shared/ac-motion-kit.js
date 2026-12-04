/* AutoClip ac-motion-kit v1 — deterministic seek-safe visual storytelling runtime.
 * 3 skins (kinetic_frameless, warm_paper_collage, swiss_editorial)
 * x 5 flagship cards (stat_kpi, bullet_list, keyword_pop, trend_spark, compare_ab)
 * x 6 motion primitives (rule_draw, clip_wipe, svg_stroke_draw, slam_spring, counter_roll, stagger_cascade).
 * Zero Math.random / Date.now / external deps.
 */
(function (global) {
  'use strict';

  var GRAIN_SVG = '<svg class="mk-grain" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg"><filter id="acg"><feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="3" stitchTiles="stitch"/></filter><rect width="100%" height="100%" filter="url(#acg)"/></svg>';
  var CHECK_ACTIVE = '<svg class="mk-check" viewBox="0 0 34 34" fill="none"><path d="M6 18.5L13.5 25.5L28 9" stroke="#FF4522" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="40" stroke-dashoffset="0"/></svg>';
  var CHECK_DONE = '<svg class="mk-check" viewBox="0 0 34 34" fill="none"><path d="M7 18.5L13.5 24.5L26.5 10" stroke="#151517" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  var CHECK_IDLE = '<svg class="mk-check" viewBox="0 0 34 34" fill="none"><circle cx="17" cy="17" r="7" stroke="#5A5650" stroke-width="3"/></svg>';

  function clamp01(v) { return v <= 0 ? 0 : v >= 1 ? 1 : v; }
  function easeOutBack(p) { var c1 = 1.70158, c3 = c1 + 1, x = clamp01(p) - 1; return 1 + c3 * x * x * x + c1 * x * x; }
  function easeOutExpo(p) { var t = clamp01(p); return t >= 1 ? 1 : 1 - Math.pow(2, -10 * t); }
  function easeOutCubic(p) { var x = 1 - clamp01(p); return 1 - x * x * x; }
  function quant(n, step) { return Math.round(n / step) * step; }

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function parseNumeric(val) {
    var m = String(val == null ? '' : val).match(/-?\d+(?:\.\d+)?/);
    if (!m) return null;
    return { num: parseFloat(m[0]), decimals: (m[0].split('.')[1] || '').length, raw: String(val), token: m[0] };
  }

  function formatCount(parsed, fromVal, progress) {
    if (!parsed) return '';
    var cur = fromVal + (parsed.num - fromVal) * easeOutExpo(progress);
    var formatted = parsed.decimals > 0 ? cur.toFixed(parsed.decimals) : String(Math.round(cur));
    return parsed.raw.replace(parsed.token, formatted);
  }

  function buildSparklineSvg(points, skin) {
    var pts = Array.isArray(points) && points.length >= 2 ? points : [10, 30, 65, 100];
    var minV = Math.min.apply(null, pts);
    var maxV = Math.max.apply(null, pts);
    var span = Math.max(1e-6, maxV - minV);
    var vw = 700, vh = 132, padX = 18, padY = 18;
    var coords = pts.map(function (v, idx) {
      var x = padX + (idx / (pts.length - 1)) * (vw - padX * 2);
      var y = vh - padY - ((v - minV) / span) * (vh - padY * 2);
      return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
    });
    var d = coords.map(function (pt, idx) { return (idx === 0 ? 'M' : 'L') + pt[0] + ' ' + pt[1]; }).join(' ');
    var last = coords[coords.length - 1];
    var areaD = d + ' L' + last[0] + ' ' + (vh - 4) + ' L' + coords[0][0] + ' ' + (vh - 4) + ' Z';
    var strokeColor = skin === 'warm_paper_collage' ? '#FF4522' : (skin === 'swiss_editorial' ? '#FF4522' : '#FF4522');
    var gridColor = skin === 'warm_paper_collage' ? 'rgba(21,21,23,0.16)' : 'rgba(250,248,245,0.16)';
    var fillOpacity = skin === 'warm_paper_collage' ? '0.16' : '0.20';

    var gridLines = skin === 'kinetic_frameless'
      ? ''
      : '<line x1="0" y1="24" x2="700" y2="24" stroke="' + gridColor + '" stroke-width="1.5" stroke-dasharray="6 6"/>' +
        '<line x1="0" y1="74" x2="700" y2="74" stroke="' + gridColor + '" stroke-width="1.5" stroke-dasharray="6 6"/>';

    return (
      '<svg class="mk-trend-svg" viewBox="0 0 ' + vw + ' ' + vh + '" preserveAspectRatio="none">' +
        gridLines +
        '<path class="mk-spark-area" d="' + areaD + '" fill="' + strokeColor + '" fill-opacity="' + fillOpacity + '"/>' +
        '<path class="mk-spark-path" d="' + d + '" fill="none" stroke="' + strokeColor + '" stroke-width="6" stroke-linecap="round" stroke-linejoin="round" pathLength="100" stroke-dasharray="100" stroke-dashoffset="0"/>' +
        '<circle class="mk-spark-dot" cx="' + last[0] + '" cy="' + last[1] + '" r="10" fill="' + strokeColor + '" stroke="#FAF8F5" stroke-width="3.5"/>' +
      '</svg>'
    );
  }

  function buildCardHtml(card, skin) {
    var p = card.props || {};
    var isPaper = skin === 'warm_paper_collage';
    var isSwiss = skin === 'swiss_editorial';

    if (card.kind === 'keyword_pop') {
      if (card.depth_layer === 'back') {
        var kwTxt = String(p.text || '').trim();
        var isCjk = /[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/.test(kwTxt);
        var backSize = 176;
        if (isCjk) {
          if (kwTxt.length > 4) backSize = Math.max(108, Math.round(780 / kwTxt.length));
        } else if (kwTxt.length > 9) {
          backSize = Math.max(96, Math.round(1680 / kwTxt.length));
        }
        return '<div class="ac-mk-kw-back">' +
          (p.sub ? '<div class="ac-mk-kw-giant-kicker">' + esc(p.sub) + '</div>' : '') +
          '<div class="ac-mk-kw-giant" style="font-size:calc(' + backSize + 'px * var(--ac-font-scale));white-space:nowrap;">' + esc(kwTxt) + '</div></div>';
      }
      return '<div class="ac-mk-kw-front"><div class="ac-mk-kw-stamp">' + esc(p.text || '') + '</div>' +
        (p.sub ? '<div class="ac-mk-kw-sub-front">' + esc(p.sub) + '</div>' : '') + '</div>';
    }

    if (card.kind === 'stat_kpi') {
      if (isPaper) {
        return '<div class="mk-paper mk-stat">' + GRAIN_SVG +
          '<div class="mk-paper-head"><span>RECORD</span><span class="tag">FIG. 01</span></div>' +
          '<div class="mk-stat-top"><div class="mk-swipe"></div><span class="mk-stat-num" data-kpi>' + esc(p.value) + '</span>' +
          (p.unit ? '<span class="mk-stat-unit">' + esc(p.unit) + '</span>' : '') + '</div>' +
          (p.label ? '<div class="mk-label">' + esc(p.label) + '</div>' : '') + '</div>';
      }
      if (isSwiss) {
        return '<div class="mk-stat"><div class="mk-stat-bar"></div><div class="mk-stat-body">' +
          '<div class="mk-stat-top"><span class="mk-stat-num" data-kpi>' + esc(p.value) + '</span>' +
          (p.unit ? '<span class="mk-stat-unit">' + esc(p.unit) + '</span>' : '') + '</div>' +
          '<div class="mk-rule"></div>' +
          (p.label ? '<div class="mk-label">' + esc(p.label) + '</div>' : '') + '</div></div>';
      }
      return '<div class="mk-stat"><div class="mk-stat-top"><span class="mk-stat-num" data-kpi>' + esc(p.value) + '</span>' +
        (p.unit ? '<span class="mk-stat-unit">' + esc(p.unit) + '</span>' : '') + '</div>' +
        '<div class="mk-rule"><div class="mk-rule-fill"></div></div>' +
        (p.label ? '<div class="mk-label">' + esc(p.label) + '</div>' : '') + '</div>';
    }

    if (card.kind === 'bullet_list') {
      var items = Array.isArray(p.items) ? p.items : [];
      if (isPaper) {
        return '<div class="mk-paper mk-list">' + GRAIN_SVG +
          '<div class="mk-paper-head"><span>' + esc(p.title || 'KEY POINTS') + '</span><span class="tag">01–0' + items.length + '</span></div>' +
          items.map(function (it, i) {
            return '<div class="mk-row" data-row-idx="' + i + '"><div class="mk-hi-bar"></div><span class="mk-check-slot">' + CHECK_IDLE + '</span><span class="mk-txt">' + esc(it.text || '') + '</span></div>';
          }).join('') + '</div>';
      }
      if (isSwiss) {
        return '<div class="mk-list"><div class="mk-list-top-rule"></div>' +
          '<div class="mk-list-kicker">' + esc(p.title || 'KEY POINTS') + ' // 01–0' + items.length + '</div>' +
          items.map(function (it, i) {
            return '<div class="mk-row" data-row-idx="' + i + '"><span class="mk-mark"></span><span class="mk-idx">0' + (i + 1) + '</span><span class="mk-txt">' + esc(it.text || '') + '</span></div>';
          }).join('') + '</div>';
      }
      return '<div class="mk-list"><div class="mk-rail-col"><div class="mk-rail-bg"></div><div class="mk-rail-lit"></div>' +
        items.map(function (_, i) { return '<div class="mk-node is-pending" data-node-idx="' + i + '"></div>'; }).join('') +
        '</div><div class="mk-rows">' +
        items.map(function (it, i) { return '<div class="mk-row" data-row-idx="' + i + '">' + esc(it.text || '') + '</div>'; }).join('') +
        '</div></div>';
    }

    if (card.kind === 'trend_spark') {
      var svg = buildSparklineSvg(p.points, skin);
      var axis = '<div class="mk-trend-axis"><span>' + esc(p.start_label || '') + '</span><span>' + esc(p.end_label || '') + '</span></div>';
      if (isPaper) {
        return '<div class="mk-paper mk-trend">' + GRAIN_SVG +
          '<div class="mk-paper-head"><span>' + esc(p.title || 'TREND') + '</span><span class="tag">DATA</span></div>' +
          '<div class="mk-trend-top"><div class="mk-trend-metric-wrap"><div class="mk-swipe" style="height:34px;bottom:4px;"></div><span class="mk-trend-metric" data-kpi>' + esc(p.metric || '') + '</span></div></div>' +
          svg + axis + '</div>';
      }
      return '<div class="mk-trend"><div class="mk-trend-top"><span class="mk-trend-title">' + esc(p.title || 'TREND') + '</span><span class="mk-trend-metric" data-kpi>' + esc(p.metric || '') + '</span></div>' + svg + axis + '</div>';
    }

    if (card.kind === 'compare_ab') {
      var L = p.left || {}, R = p.right || {}, win = p.winner === 'left' ? 'left' : 'right';
      var lCls = 'mk-cmp-col left' + (win === 'left' ? ' is-winner' : '');
      var rCls = 'mk-cmp-col right' + (win === 'right' ? ' is-winner' : '');
      var grid = '<div class="mk-cmp-grid">' +
        '<div class="' + lCls + '"><span class="mk-cmp-lbl">' + esc(L.label || 'BEFORE') + '</span>' + (isPaper && win === 'left' ? '<div class="mk-hi-win"></div>' : '') + '<span class="mk-cmp-val">' + esc(L.value || '') + '</span></div>' +
        '<div class="mk-cmp-div"></div>' +
        '<div class="' + rCls + '"><span class="mk-cmp-lbl">' + esc(R.label || 'AFTER') + '</span>' + (isPaper && win === 'right' ? '<div class="mk-hi-win"></div>' : '') + '<span class="mk-cmp-val">' + esc(R.value || '') + '</span></div>' +
      '</div>';
      if (isPaper) {
        return '<div class="mk-paper mk-cmp">' + GRAIN_SVG +
          '<div class="mk-paper-head"><span>' + esc(p.kicker || 'COMPARISON') + '</span><span class="tag">A / B</span></div>' + grid + '</div>';
      }
      if (isSwiss) {
        return '<div class="mk-cmp"><div class="mk-cmp-top-rule"></div><div class="mk-cmp-kicker">' + esc(p.kicker || 'COMPARISON // A VS B') + '</div>' + grid + '</div>';
      }
      return '<div class="mk-cmp"><div class="mk-cmp-kicker">' + esc(p.kicker || 'COMPARISON') + '</div>' + grid + '</div>';
    }

    if (card.kind === 'timeline_steps') {
      var steps = Array.isArray(p.steps) ? p.steps : [];
      var trackHtml = '<div class="mk-tl-track"><div class="mk-tl-line"></div><div class="mk-tl-line-lit"></div>' +
        steps.map(function (st, idx) {
          return '<div class="mk-tl-step" data-step-idx="' + idx + '"><span class="mk-tl-dot"></span><span class="mk-tl-tag">' + esc(st.tag || ('0' + (idx + 1))) + '</span><span class="mk-tl-lbl">' + esc(st.label || '') + '</span></div>';
        }).join('') + '</div>';
      if (isPaper) {
        return '<div class="mk-paper mk-tl">' + GRAIN_SVG + '<div class="mk-paper-head"><span>' + esc(p.title || 'TIMELINE') + '</span><span class="tag">SEQ</span></div>' + trackHtml + '</div>';
      }
      return '<div class="mk-tl"><div class="mk-tl-head">' + esc(p.title || 'TIMELINE') + '</div>' + trackHtml + '</div>';
    }

    if (card.kind === 'quote_callout') {
      var qHtml = esc(p.quote || '');
      if (p.highlight) {
        var hiEsc = esc(p.highlight);
        qHtml = qHtml.replace(hiEsc, function () { return '<mark>' + hiEsc + '</mark>'; });
      }
      var meta = [p.author, p.source].filter(Boolean).join(' // ');
      if (isPaper) {
        return '<div class="mk-paper mk-quote">' + GRAIN_SVG + '<div class="mk-paper-head"><span>CLIPPING</span><span class="tag">QUOTE</span></div><div class="mk-q-text">“' + qHtml + '”</div>' + (meta ? '<div class="mk-q-meta">— ' + esc(meta) + '</div>' : '') + '</div>';
      }
      return '<div class="mk-quote">' + (isSwiss ? '' : '<div class="mk-q-mark">“</div>') + '<div class="mk-q-text">' + qHtml + '</div>' + (meta ? '<div class="mk-q-meta">— ' + esc(meta) + '</div>' : '') + '</div>';
    }

    if (card.kind === 'chapter_stamp') {
      var inner = '<div class="mk-chap-rule"></div><div class="mk-chap-row"><span class="mk-chap-num">' + esc(p.number || '01') + '</span><div class="mk-chap-body"><span class="mk-chap-kicker">' + esc(p.kicker || 'PART') + '</span><span class="mk-chap-title">' + esc(p.title || '') + '</span></div></div>';
      if (isPaper) {
        return '<div class="mk-paper mk-chap">' + GRAIN_SVG + '<div class="mk-paper-head"><span>SECTION</span><span class="tag">' + esc(p.number || '01') + '</span></div>' + inner + '</div>';
      }
      return '<div class="mk-chap">' + inner + '</div>';
    }
    return '';
  }

  function applyEntrancePrimitive(el, primitive, inP, outP, scaleBase) {
    var ep = easeOutExpo(inP);
    var op = quant(Math.min(easeOutCubic(inP), outP), 0.02);
    el.style.opacity = String(op);

    if (primitive === 'clip_wipe') {
      var clipR = quant((1 - ep) * 100, 1);
      el.style.clipPath = clipR > 0 ? 'inset(0 ' + clipR + '% 0 0)' : 'none';
      el.style.transform = 'scale(' + quant(scaleBase, 0.005) + ')';
      return 'cw:' + op + ':' + clipR;
    }
    if (primitive === 'slam_spring') {
      var sc = quant(scaleBase * (0.82 + 0.18 * easeOutBack(inP)), 0.005);
      el.style.clipPath = 'none';
      el.style.transform = 'scale(' + sc + ')';
      return 'ss:' + op + ':' + sc;
    }
    var ty = quant((1 - ep) * 20 + (1 - outP) * 16, 1);
    el.style.clipPath = 'none';
    el.style.transform = 'translate3d(0,' + ty + 'px,0) scale(' + quant(scaleBase, 0.005) + ')';
    return 'mv:' + op + ':' + ty;
  }

  function mount(root, payload, opts) {
    var layerMode = (opts && opts.layer) || 'all';
    var skin = payload.skin || (payload.style_recipe && payload.style_recipe.skin) || 'kinetic_frameless';
    var vars = (payload.style_recipe && payload.style_recipe.variables) || {};
    var docStyle = document.documentElement.style;
    var SAFE_HEX = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/;
    if (vars.accent_color && SAFE_HEX.test(String(vars.accent_color).trim())) docStyle.setProperty('--ac-accent', String(vars.accent_color).trim());
    if (vars.ink_color && SAFE_HEX.test(String(vars.ink_color).trim())) docStyle.setProperty('--ac-ink', String(vars.ink_color).trim());
    if (vars.font_scale && isFinite(Number(vars.font_scale))) docStyle.setProperty('--ac-font-scale', String(Number(vars.font_scale)));

    root.innerHTML = '';
    var stage = document.createElement('div');
    stage.className = 'ac-mk-stage skin-' + skin;
    root.appendChild(stage);

    // Soft edgeless chest scrim for kinetic_frameless & swiss_editorial (light-collar safe)
    var scrimEl = null;
    if (layerMode !== 'back' && skin !== 'warm_paper_collage') {
      scrimEl = document.createElement('div');
      scrimEl.className = 'ac-mk-chest-scrim';
      stage.appendChild(scrimEl);
    }

    var hookEl = null;
    var cold = payload.cold_open || {};
    var coldDur = cold.enabled ? Math.max(1.8, (cold.source_end || 2.8) - (cold.source_start || 0)) : 0;
    if (layerMode !== 'back' && cold.enabled && cold.hook_headline) {
      hookEl = document.createElement('div');
      hookEl.className = 'ac-mk-hook';
      hookEl.innerHTML = '<div class="ac-mk-hook-kicker">' + esc(cold.kicker || 'COLD OPEN') + '</div><div class="ac-mk-hook-headline">' + esc(cold.hook_headline) + '</div>';
      stage.appendChild(hookEl);
    }

    var cardNodes = (payload.cards || []).filter(function (card) {
      var cardLayer = card.depth_layer === 'back' ? 'back' : 'front';
      return layerMode === 'all' || layerMode === cardLayer;
    }).map(function (card) {
      var slot = document.createElement('div');
      var isBack = card.depth_layer === 'back';
      slot.className = 'ac-mk-slot ' + (isBack ? 'layer-back' : 'zone-' + (card.zone || 'lower_mid'));
      if (card.top_px) slot.style.top = card.top_px + 'px';
      slot.dataset.cardId = card.id;
      var csFrame = null;
      if (card.kind === 'custom_scene') {
        var cp = card.props || {};
        var csVars = getComputedStyle(stage);
        var inhCss = ':root{' +
          '--ac-accent:' + (csVars.getPropertyValue('--ac-accent').trim() || '#F59E0B') + ';' +
          '--ac-ink:' + (csVars.getPropertyValue('--ac-ink').trim() || '#FAF8F5') + ';' +
          '--ac-surface:' + (csVars.getPropertyValue('--ac-surface').trim() || '#141416') + ';' +
          '--ac-display:' + (csVars.getPropertyValue('--ac-display').trim() || 'sans-serif') + ';' +
          '--ac-mono:' + (csVars.getPropertyValue('--ac-mono').trim() || 'monospace') + ';' +
          '--ac-font-scale:' + (csVars.getPropertyValue('--ac-font-scale').trim() || '1') + ';' +
          '--ac-p:0;--ac-t:0;}' +
          'html,body{margin:0;padding:0;width:100%;height:100%;background:transparent;overflow:hidden;}' +
          '.mk-cs-root{width:100%;height:100%;display:flex;align-items:center;justify-content:center;}' +
          '.mk-cs-root svg{max-width:100%;max-height:100%;display:block;}' +
          '*,*::before,*::after{animation-play-state:paused!important;}';
        csFrame = document.createElement('iframe');
        csFrame.className = 'mk-cs-frame';
        csFrame.setAttribute('sandbox', 'allow-same-origin');
        csFrame.setAttribute('scrolling', 'no');
        csFrame.srcdoc = '<!DOCTYPE html><html><head><meta charset="utf-8">' +
          '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; script-src \'none\';">' +
          '<style>' + inhCss + String(cp.css_scoped || '') + '</style></head>' +
          '<body><div class="mk-cs-root" data-cs-id="' + esc(card.id) + '">' + String(cp.markup || '') + '</div></body></html>';
        slot.appendChild(csFrame);
      } else {
        slot.innerHTML = buildCardHtml(card, skin);
      }
      slot.style.opacity = '0';
      stage.appendChild(slot);
      var kpiEl = slot.querySelector('[data-kpi]');
      return {
        card: card,
        el: slot,
        csFrame: csFrame,
        kpiEl: kpiEl,
        kpiParsed: kpiEl ? parseNumeric(kpiEl.textContent) : null,
        ruleEl: slot.querySelector('.mk-rule, .mk-list-top-rule, .mk-swipe, .mk-chap-rule'),
        sparkPath: slot.querySelector('.mk-spark-path'),
        sparkArea: slot.querySelector('.mk-spark-area'),
        sparkDot: slot.querySelector('.mk-spark-dot'),
        rowEls: Array.prototype.slice.call(slot.querySelectorAll('[data-row-idx]')),
        nodeEls: Array.prototype.slice.call(slot.querySelectorAll('[data-node-idx]')),
        stepEls: Array.prototype.slice.call(slot.querySelectorAll('[data-step-idx]')),
        tlLit: slot.querySelector('.mk-tl-line-lit'),
        railLit: slot.querySelector('.mk-rail-lit'),
      };
    });

    var captionEl = null;
    if (layerMode !== 'back') {
      captionEl = document.createElement('div');
      captionEl.className = 'ac-mk-caption';
      stage.appendChild(captionEl);
    }

    var captions = Array.isArray(payload.captions) ? payload.captions : [];
    var activeNodes = [];

    function renderFrame(t) {
      var hashParts = [];
      activeNodes = [];
      var lowerCardVisible = false;

      if (hookEl) {
        if (t >= 0 && t < coldDur) {
          var outP = t > coldDur - 0.25 ? clamp01((coldDur - t) / 0.25) : 1;
          var op = quant(outP, 0.02);
          hookEl.style.opacity = String(op);
          hookEl.style.transform = 'translate3d(0,' + quant((1 - outP) * -18, 1) + 'px,0)';
          activeNodes.push({ id: 'cold_open_hook', el: hookEl });
          hashParts.push('hook:' + op);
        } else {
          hookEl.style.opacity = '0';
          hashParts.push('hook:off');
        }
      }

      for (var i = 0; i < cardNodes.length; i++) {
        var e = cardNodes[i], c = e.card;
        if (t < c.start || t > c.end) {
          e.el.style.opacity = '0';
          hashParts.push(c.id + ':off');
          continue;
        }
        if (c.depth_layer !== 'back' && (c.zone === 'lower_mid' || c.zone === 'center_stage')) lowerCardVisible = true;
        var inP = clamp01((t - c.start) / 0.32);
        var outP2 = t > c.end - 0.22 ? clamp01((c.end - t) / 0.22) : 1;
        var h = applyEntrancePrimitive(e.el, c.motion_in || 'clip_wipe', inP, outP2, c.card_scale || 1);
        activeNodes.push({ id: c.id, el: e.el });

        // rule_draw primitive
        if (e.ruleEl) {
          var rp = quant(easeOutExpo(clamp01((t - c.start) / 0.36)), 0.02);
          e.ruleEl.style.transform = 'scaleX(' + rp + ')';
          h += ':rl=' + rp;
        }
        // counter_roll primitive
        if (e.kpiEl && e.kpiParsed) {
          var fin = c.count_finish_sec || (c.start + 0.55);
          var cp = clamp01((t - c.start) / Math.max(0.12, fin - c.start));
          var txt = formatCount(e.kpiParsed, Number((c.props || {}).count_from || 0), cp);
          if (e.kpiEl.textContent !== txt) e.kpiEl.textContent = txt;
          h += ':v=' + txt;
        }
        // svg_stroke_draw primitive (trend_spark live curve draw)
        if (e.sparkPath) {
          var sp = quant(easeOutExpo(clamp01((t - c.start) / 0.58)), 0.02);
          e.sparkPath.style.strokeDashoffset = String(Math.round((1 - sp) * 100));
          if (e.sparkArea) e.sparkArea.style.opacity = String(sp);
          if (e.sparkDot) e.sparkDot.style.opacity = sp >= 0.92 ? '1' : '0';
          h += ':sp=' + sp;
        }
        // stagger_cascade primitive (bullet_list word-anchored reveal)
        if (c.kind === 'bullet_list' && e.rowEls.length) {
          var items = (c.props && c.props.items) || [];
          var activeIdx = -1;
          for (var k = 0; k < items.length; k++) {
            if (t >= (items[k].reveal_at || c.start)) activeIdx = k;
          }
          if (e.railLit && items.length > 1) {
            var frac = activeIdx <= 0 ? 0.05 : Math.min(1, activeIdx / (items.length - 1));
            e.railLit.style.height = Math.round(frac * 82) + '%';
          }
          for (var j = 0; j < e.rowEls.length; j++) {
            var revAt = (items[j] && items[j].reveal_at) || c.start;
            var rProg = clamp01((t - revAt) / 0.24);
            var isAct = j === activeIdx;
            e.rowEls[j].classList.toggle('is-active', isAct);
            if (e.nodeEls[j]) {
              e.nodeEls[j].classList.toggle('is-active', isAct);
              e.nodeEls[j].classList.toggle('is-pending', j > activeIdx);
            }
            var chk = e.rowEls[j].querySelector('.mk-check-slot');
            if (chk) chk.innerHTML = isAct ? CHECK_ACTIVE : (j < activeIdx ? CHECK_DONE : CHECK_IDLE);
            var rowOp = rProg <= 0 ? 0 : quant((isAct ? 1.0 : 0.88) * easeOutCubic(rProg), 0.04);
            e.rowEls[j].style.opacity = String(rowOp);
            h += ':r' + j + '=' + rowOp + (isAct ? '!' : '');
          }
        }
        // timeline_steps progressive SVG/line reveal
        if (c.kind === 'timeline_steps' && e.stepEls.length) {
          var steps = (c.props && c.props.steps) || [];
          var actS = 0;
          for (var s = 0; s < steps.length; s++) {
            if (t >= (steps[s].reveal_at || c.start)) actS = s;
          }
          if (e.tlLit && steps.length > 1) {
            var pct = Math.round((actS / (steps.length - 1)) * 96);
            e.tlLit.style.width = pct + '%';
          }
          for (var si = 0; si < e.stepEls.length; si++) {
            var revS = (steps[si] && steps[si].reveal_at) || c.start;
            var sOp = t < revS ? 0.48 : (si === actS ? 1.0 : 0.86);
            e.stepEls[si].classList.toggle('is-active', si === actS);
            e.stepEls[si].classList.toggle('is-done', si < actS);
            e.stepEls[si].style.opacity = String(sOp);
            h += ':s' + si + '=' + sOp + (si === actS ? '!' : '');
          }
        }
        // custom_scene Zero-JS deterministic CSS variable scrubbing (--ac-t, --ac-p)
        if (c.kind === 'custom_scene' && e.csFrame) {
          var csT = Math.max(0, t - c.start);
          var csP = clamp01(csT / Math.max(0.05, c.end - c.start));
          try {
            var csDoc = e.csFrame.contentDocument;
            if (csDoc && csDoc.documentElement) {
              csDoc.documentElement.style.setProperty('--ac-t', csT.toFixed(3));
              csDoc.documentElement.style.setProperty('--ac-p', csP.toFixed(4));
            }
          } catch (_err) { /* sandboxed iframe not ready yet */ }
          h += ':cs=' + quant(csP, 0.02);
        }
        hashParts.push(c.id + ':' + h);
      }

      if (scrimEl) {
        scrimEl.style.opacity = lowerCardVisible ? '1' : '0';
        hashParts.push('scrim:' + (lowerCardVisible ? '1' : '0'));
      }

      if (captionEl) {
        var capHit = null;
        for (var m = 0; m < captions.length; m++) {
          if (t >= captions[m].start && t <= captions[m].end) { capHit = captions[m]; break; }
        }
        if (capHit) {
          var words = capHit.words || [];
          var actW = -1;
          for (var w = 0; w < words.length; w++) {
            if (t >= words[w].start && t <= words[w].end) { actW = w; break; }
          }
          var capKey = 'cap:' + capHit.start + ':' + actW;
          if (captionEl.dataset.capKey !== capKey) {
            captionEl.dataset.capKey = capKey;
            captionEl.innerHTML = '<div class="ac-mk-caption-line">' + (words.length
              ? words.map(function (wd, idx) { return '<span class="ac-mk-caption-word' + (idx === actW ? ' active' : '') + '">' + esc(wd.text) + '</span>'; }).join(' ')
              : esc(capHit.text || '')) + '</div>';
          }
          captionEl.style.opacity = '1';
          activeNodes.push({ id: 'caption', el: captionEl });
          hashParts.push(capKey);
        } else {
          captionEl.style.opacity = '0';
          hashParts.push('cap:off');
        }
      }

      return hashParts.join('|');
    }

    function occupiedRects() {
      return activeNodes.map(function (item) {
        var r = item.el.getBoundingClientRect();
        return { id: item.id, x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) };
      });
    }

    global.__AC_SEEK__ = renderFrame;
    return { renderFrame: renderFrame, occupiedRects: occupiedRects };
  }

  global.ACMotionKit = { mount: mount };
})(window);
