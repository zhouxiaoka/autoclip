/* AutoClip Template SDK V3 (zero-dependency, deterministic, seek-safe).
 * Consumes backend-authoritative fill.screens[] (with legacy moments fallback),
 * binds ACLayoutSolver for universal 16:9 + 9:16 spatial avoidance,
 * and exposes word-boundary-safe highlighting + min_font_px readability guardrails.
 */
(function (root, factory) {
  'use strict';
  var solver = (root && root.ACLayoutSolver) || (typeof require === 'function' ? require('./ac-layout-solver.js') : null);
  var api = factory(solver, root);
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ACTemplateV3 = api;
  }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this), function (ACLayoutSolver, root) {
  'use strict';

  var CJK_RE = /[\u2E80-\u2FFF\u3000-\u30FF\u31F0-\u31FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF\uF900-\uFAFF\uFF00-\uFFEF]/;
  var LATIN_WORD_CHAR = /[A-Za-z0-9_\u00C0-\u024F\u0400-\u04FF\u1E00-\u1EFF]/;

  function num(v, fallback) {
    var n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  }

  function clamp01(x) {
    return x < 0 ? 0 : (x > 1 ? 1 : x);
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function escapeRegExp(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function joinTokens(list) {
    if (!Array.isArray(list) || !list.length) return '';
    var out = '';
    var prev = '';
    for (var i = 0; i < list.length; i++) {
      var item = list[i];
      var tok = item && (item.w !== undefined ? item.w : (item.s !== undefined ? item.s : item.text));
      if (!tok) continue;
      var text = String(tok);
      if (prev && !/\s/.test(prev.charAt(prev.length - 1)) && !/\s/.test(text.charAt(0)) &&
        !CJK_RE.test(prev.charAt(prev.length - 1)) && !CJK_RE.test(text.charAt(0))) {
        out += ' ';
      }
      prev = text;
      out += text;
    }
    return out.trim();
  }

  function detectLang(text, fallback) {
    if (fallback) return String(fallback);
    return CJK_RE.test(String(text || '')) ? 'zh' : 'en';
  }

  function normalizeScreen(raw) {
    if (!raw || typeof raw !== 'object') return null;
    var pRaw = raw.primary && typeof raw.primary === 'object'
      ? raw.primary
      : { text: String(raw.primary || ''), lang: detectLang(raw.primary) };
    var pText = String(pRaw.text || '').trim();
    var sRaw = raw.secondary;
    var secondary = null;
    if (sRaw && typeof sRaw === 'object') {
      var sText = String(sRaw.text || '').trim();
      if (sText) {
        secondary = { text: sText, lang: detectLang(sText, sRaw.lang) };
      }
    } else if (typeof sRaw === 'string' && sRaw.trim()) {
      secondary = { text: sRaw.trim(), lang: detectLang(sRaw) };
    }
    return {
      t0: num(raw.t0, 0),
      t1: num(raw.t1, num(raw.t0, 0)),
      primary: {
        text: pText,
        lang: detectLang(pText, pRaw.lang),
        words: Array.isArray(pRaw.words) ? pRaw.words : undefined
      },
      secondary: secondary,
      emphasis: raw.emphasis !== undefined ? raw.emphasis : null,
      speaker: raw.speaker || null
    };
  }

  /* Project legacy fill.moments[] or fill.words[] into V3 screens[] without re-splitting. */
  function projectLegacyMoment(m, data) {
    var zhParts = Array.isArray(m.zh) ? m.zh : [];
    var primaryText = joinTokens(zhParts);
    var secondaryText = (data && data.subtitle_mode === 'single') ? '' : joinTokens(m.en);
    if (secondaryText && secondaryText.replace(/\s/g, '') === primaryText.replace(/\s/g, '')) {
      secondaryText = '';
    }
    var emList = [];
    for (var i = 0; i < zhParts.length; i++) {
      if (zhParts[i] && zhParts[i].hl) emList.push(String(zhParts[i].hl));
      else if (zhParts[i] && zhParts[i].key && zhParts[i].s) emList.push(String(zhParts[i].s));
    }
    var audLang = data && data.audience_language ? String(data.audience_language) : detectLang(primaryText);
    return {
      t0: num(m.t0, 0),
      t1: num(m.t1, num(m.t0, 0)),
      primary: {
        text: primaryText,
        lang: detectLang(primaryText, audLang)
      },
      secondary: secondaryText ? { text: secondaryText, lang: detectLang(secondaryText) } : null,
      emphasis: emList.length ? emList : null,
      speaker: m.speaker || null
    };
  }

  function screens(data) {
    if (!data || typeof data !== 'object') return [];
    if (Array.isArray(data.screens) && data.screens.length) {
      var out = [];
      for (var i = 0; i < data.screens.length; i++) {
        var s = normalizeScreen(data.screens[i]);
        if (s) out.push(s);
      }
      return out;
    }
    if (Array.isArray(data.moments) && data.moments.length) {
      var projected = [];
      for (var j = 0; j < data.moments.length; j++) {
        projected.push(projectLegacyMoment(data.moments[j], data));
      }
      return projected;
    }
    if (Array.isArray(data.words) && data.words.length) {
      var fps = num(data.fps, 30);
      var fromWords = [];
      for (var k = 0; k < data.words.length; k++) {
        var w = data.words[k];
        if (!w) continue;
        var pText = String(w.text || '').replace(/\n/g, ' ').trim();
        var sText = (data.subtitle_mode === 'single') ? '' : String(w.original || '').trim();
        fromWords.push({
          t0: num(w.start_frame, 0) / fps,
          t1: num(w.end_frame, 0) / fps,
          primary: { text: pText, lang: detectLang(pText, data.audience_language) },
          secondary: sText && sText !== pText ? { text: sText, lang: detectLang(sText) } : null,
          emphasis: null,
          speaker: w.speaker || null
        });
      }
      return fromWords;
    }
    return [];
  }

  function screenAt(data, t) {
    var sec = num(t, 0);
    var list = screens(data);
    for (var i = 0; i < list.length; i++) {
      var s = list[i];
      if (sec >= s.t0 && sec < s.t1) {
        var dur = Math.max(0.001, s.t1 - s.t0);
        var age = Math.max(0, sec - s.t0);
        return {
          screen: s,
          index: i,
          age: age,
          duration: dur,
          progress: clamp01(age / dur)
        };
      }
    }
    return { screen: null, index: -1, age: 0, duration: 0, progress: 0 };
  }

  /* Word-boundary-safe highlight renderer.
   * Never highlights mid-word in Latin scripts (e.g. "AI" will not match "training").
   * Matches CJK phrases directly and always HTML-escapes both text and highlights.
   */
  function highlightHtml(text, emphasis, opts) {
    var raw = String(text == null ? '' : text);
    if (!raw) return '';
    opts = opts || {};
    var hlClass = String(opts.highlightClass || 'hl').replace(/[^A-Za-z0-9_-]/g, '') || 'hl';
    var terms = [];
    if (Array.isArray(emphasis)) {
      for (var i = 0; i < emphasis.length; i++) {
        var item = String(emphasis[i] || '').trim();
        if (item) terms.push(item);
      }
    } else if (typeof emphasis === 'string' && emphasis.trim()) {
      terms.push(emphasis.trim());
    }
    if (!terms.length) return esc(raw);

    // Longest terms first to avoid partial shadowing.
    terms.sort(function (a, b) { return b.length - a.length; });
    var ranges = [];
    for (var tIdx = 0; tIdx < terms.length; tIdx++) {
      var term = terms[tIdx];
      var isLatinStart = LATIN_WORD_CHAR.test(term.charAt(0));
      var isLatinEnd = LATIN_WORD_CHAR.test(term.charAt(term.length - 1));
      var re = new RegExp(escapeRegExp(term), opts.caseSensitive ? 'g' : 'gi');
      var m;
      while ((m = re.exec(raw)) !== null) {
        var start = m.index;
        var end = start + m[0].length;
        if (isLatinStart && start > 0 && LATIN_WORD_CHAR.test(raw.charAt(start - 1))) continue;
        if (isLatinEnd && end < raw.length && LATIN_WORD_CHAR.test(raw.charAt(end))) continue;
        // Skip overlaps with earlier matched ranges.
        var collides = false;
        for (var r = 0; r < ranges.length; r++) {
          if (start < ranges[r].end && end > ranges[r].start) {
            collides = true;
            break;
          }
        }
        if (!collides) ranges.push({ start: start, end: end });
      }
    }

    if (!ranges.length) return esc(raw);
    ranges.sort(function (a, b) { return a.start - b.start; });
    var out = '';
    var cursor = 0;
    for (var k = 0; k < ranges.length; k++) {
      if (ranges[k].start > cursor) {
        out += esc(raw.slice(cursor, ranges[k].start));
      }
      out += '<span class="' + hlClass + '">' + esc(raw.slice(ranges[k].start, ranges[k].end)) + '</span>';
      cursor = ranges[k].end;
    }
    if (cursor < raw.length) out += esc(raw.slice(cursor));
    return out;
  }

  /* Enforce readability floor >= minFontPx while fitting maxLines within maxWidth. */
  function fitFontPx(text, maxWidth, fontPx, minFontPx, maxLines) {
    var floor = Math.max(16, Math.round(num(minFontPx, 28)));
    var ceil = Math.max(floor, Math.round(num(fontPx, 44)));
    var limit = Math.max(1, Math.round(num(maxLines, 2)));
    var s = String(text || '').trim();
    if (!s || !ACLayoutSolver) return ceil;
    for (var size = ceil; size >= floor; size -= 2) {
      if (ACLayoutSolver.estimateLines(s, size, maxWidth) <= limit) {
        return size;
      }
    }
    return floor;
  }

  function defaultMeasureBoxes(data, screen, prefs, canvas) {
    var W = canvas[0];
    var H = canvas[1];
    var isLandscape = W > H;
    var fontPx = Math.round(num(prefs.font_px, isLandscape ? 42 : 48));
    var minFontPx = Math.round(num(prefs.min_font_px, isLandscape ? 28 : 34));
    var maxTotalLines = Math.round(num(prefs.max_total_lines, 3));
    var boxRatio = num(prefs.subtitle_box_width_ratio, 0.86);

    var titleLines = Array.isArray(data && data.title_lines)
      ? data.title_lines.map(function (x) { return String(x || '').trim(); }).filter(Boolean)
      : [];
    var titleBox = null;
    if (titleLines.length) {
      var titleFont = Math.round(num(prefs.title_font_px, isLandscape ? 44 : 54));
      var maxTitleW = Math.round(W * num(prefs.title_box_width_ratio, isLandscape ? 0.62 : 0.84));
      var estW = 0;
      for (var i = 0; i < titleLines.length; i++) {
        estW = Math.max(estW, ACLayoutSolver ? ACLayoutSolver.estimateTextWidth(titleLines[i], titleFont) : maxTitleW);
      }
      var titleW = Math.min(maxTitleW, Math.max(Math.round(W * 0.28), estW + 48));
      var titleH = Math.round(titleLines.length * titleFont * 1.28 + 28);
      titleBox = { w: titleW, h: titleH };
    }

    var subBox = null;
    if (screen && screen.primary && screen.primary.text) {
      var subW = Math.round(W * boxRatio);
      var pText = screen.primary.text;
      var sText = screen.secondary && screen.secondary.text ? screen.secondary.text : '';
      var maxPrimaryLines = sText ? 2 : maxTotalLines;
      var fittedPrimary = fitFontPx(pText, subW - 32, fontPx, minFontPx, maxPrimaryLines);
      var pLines = ACLayoutSolver ? Math.min(maxPrimaryLines, ACLayoutSolver.estimateLines(pText, fittedPrimary, subW - 32)) : 1;
      var secFont = Math.max(Math.round(minFontPx * 0.82), Math.round(fittedPrimary * 0.72));
      var sLines = (sText && ACLayoutSolver) ? Math.min(2, ACLayoutSolver.estimateLines(sText, secFont, subW - 32)) : (sText ? 1 : 0);
      var subH = Math.round(pLines * fittedPrimary * 1.32 + sLines * secFont * 1.32 + (sLines ? 28 : 20));
      subBox = {
        w: subW,
        h: subH,
        primaryText: pText,
        secondaryText: sText,
        primaryLang: screen.primary.lang,
        secondaryLang: screen.secondary ? screen.secondary.lang : null,
        font_px: fittedPrimary,
        min_font_px: minFontPx,
        max_total_lines: maxTotalLines
      };
    }

    return { title: titleBox, subtitle: subBox };
  }

  function create(config) {
    config = config || {};
    var state = {
      data: null,
      lastLayout: null
    };

    function resolveCanvas(data) {
      if (config.layout && Array.isArray(config.layout.canvas)) return config.layout.canvas;
      if (data && data.scene_geometry && Array.isArray(data.scene_geometry.canvas)) return data.scene_geometry.canvas;
      if (data && Array.isArray(data.canvas)) return data.canvas;
      if (data && num(data.width, 0) > 0 && num(data.height, 0) > 0) return [num(data.width, 1080), num(data.height, 1920)];
      return [1080, 1920];
    }

    function setData(data) {
      state.data = data || {};
      state.lastLayout = null;
      if (typeof config.onData === 'function') {
        config.onData(state.data);
      }
    }

    function renderFrame(t) {
      var data = state.data || {};
      var sec = num(t, 0);
      var canvas = resolveCanvas(data);
      var hit = screenAt(data, sec);
      var prefs = Object.assign({ canvas: canvas, t: sec }, config.layout || {});
      var geom = ACLayoutSolver ? ACLayoutSolver.geometryAt(data.scene_geometry, sec, canvas, canvas) : { canvas: canvas, faces: [], protected_regions: [], letterbox_bars: { top: 0, bottom: 0, left: 0, right: 0 } };
      var boxes = typeof config.measure === 'function'
        ? config.measure({ data: data, t: sec, canvas: canvas, screen: hit.screen, prefs: prefs, geometry: geom })
        : defaultMeasureBoxes(data, hit.screen, prefs, canvas);
      var layout = ACLayoutSolver ? ACLayoutSolver.resolve(prefs, geom, boxes) : {
        canvas: canvas,
        safe_rect: { x: 28, y: 28, w: canvas[0] - 56, h: canvas[1] - 56 },
        title: null,
        subtitle: null,
        occupied_rects: [],
        occupiedRects: function () { return []; }
      };
      state.lastLayout = layout;

      var titleLines = Array.isArray(data.title_lines) ? data.title_lines : [];
      var ctx = {
        data: data,
        t: sec,
        canvas: canvas,
        screen: hit.screen,
        screenMeta: hit,
        geometry: geom,
        layout: layout,
        titleLines: titleLines,
        titleText: titleLines.join(' ').trim(),
        kickerText: String(data.kicker || '').trim(),
        esc: esc,
        highlightHtml: highlightHtml,
        fitFontPx: fitFontPx
      };
      if (typeof config.render === 'function') {
        return config.render(ctx);
      }
      return ctx;
    }

    function occupiedRects() {
      if (state.lastLayout && typeof state.lastLayout.occupiedRects === 'function') {
        return state.lastLayout.occupiedRects();
      }
      return [];
    }

    var renderer = {
      setData: setData,
      renderFrame: renderFrame,
      occupiedRects: occupiedRects,
      getLastLayout: function () { return state.lastLayout; }
    };

    if (config.autoMount !== false && root && typeof root === 'object') {
      root.__AC_RENDERER__ = renderer;
      root.setData = setData;
      root.renderFrame = renderFrame;
      root.occupiedRects = occupiedRects;
    }
    return renderer;
  }

  return {
    version: '3.0.0',
    esc: esc,
    screens: screens,
    screenAt: screenAt,
    highlightHtml: highlightHtml,
    fitFontPx: fitFontPx,
    create: create
  };
});
