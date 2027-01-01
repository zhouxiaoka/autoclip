/* AutoClip Layout Solver V3 (zero-dependency, deterministic, seek-safe).
 * Universal spatial avoidance for 16:9 (1920x1080), 9:16 (1080x1920), and any canvas.
 * Resolves title and subtitle rects avoiding faces, name straps, PiP speakers,
 * burned captions, burned titles, and UI focus while respecting safe margins and letterbox bars.
 */
(function (root, factory) {
  'use strict';
  var api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ACLayoutSolver = api;
  }
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this), function () {
  'use strict';

  var DEFAULT_CANVAS = [1080, 1920];
  var HARD_MIN_SAFE_MARGIN_PX = 28;
  var CJK_RE = /[\u2E80-\u2FFF\u3000-\u30FF\u31F0-\u31FF\u3400-\u4DBF\u4E00-\u9FFF\uAC00-\uD7AF\uF900-\uFAFF\uFF00-\uFFEF]/;
  var OBSTACLE_WEIGHTS = {
    face: 1000,
    pip_speaker: 950,
    placed_slot: 900,
    name_strap: 850,
    burned_caption: 800,
    title_burnin: 750,
    ui_focus: 400
  };

  function num(v, fallback) {
    var n = Number(v);
    return Number.isFinite(n) ? n : fallback;
  }

  function clamp(v, lo, hi) {
    if (hi < lo) return lo;
    return v < lo ? lo : (v > hi ? hi : v);
  }

  function resolveCanvas(prefsCanvas, geomCanvas) {
    var src = (Array.isArray(prefsCanvas) && prefsCanvas.length >= 2) ? prefsCanvas
      : ((Array.isArray(geomCanvas) && geomCanvas.length >= 2) ? geomCanvas : DEFAULT_CANVAS);
    var w = Math.max(160, Math.round(num(src[0], DEFAULT_CANVAS[0])));
    var h = Math.max(160, Math.round(num(src[1], DEFAULT_CANVAS[1])));
    return [w, h];
  }

  function normToPxRect(box, W, H, kind) {
    if (!box || typeof box !== 'object') return null;
    var rx = num(box.x, NaN);
    var ry = num(box.y, NaN);
    var rw = num(box.w, NaN);
    var rh = num(box.h, NaN);
    if (!Number.isFinite(rx) || !Number.isFinite(ry) || !Number.isFinite(rw) || !Number.isFinite(rh)) return null;
    if (rw <= 0 || rh <= 0) return null;
    // Normalized 0..1 coordinates when all values are <= 1.001; otherwise pixel coordinates.
    var isNorm = rx >= -0.001 && ry >= -0.001 && rw <= 1.001 && rh <= 1.001 && (rx + rw) <= 1.05 && (ry + rh) <= 1.05;
    var x = isNorm ? rx * W : rx;
    var y = isNorm ? ry * H : ry;
    var w = isNorm ? rw * W : rw;
    var h = isNorm ? rh * H : rh;
    var x0 = clamp(x, 0, W);
    var y0 = clamp(y, 0, H);
    var x1 = clamp(x + w, 0, W);
    var y1 = clamp(y + h, 0, H);
    if (x1 <= x0 || y1 <= y0) return null;
    return {
      x: Math.round(x0),
      y: Math.round(y0),
      w: Math.round(x1 - x0),
      h: Math.round(y1 - y0),
      kind: kind || box.kind || 'face'
    };
  }

  function normBarPx(val, dim) {
    var n = num(val, 0);
    if (n <= 0) return 0;
    return Math.round(n <= 1 ? clamp(n, 0, 0.5) * dim : clamp(n, 0, dim * 0.5));
  }

  function geometryAt(sceneGeometry, t, fallbackCanvas, forceCanvas) {
    var sec = num(t, 0);
    var canvas = forceCanvas
      ? resolveCanvas(forceCanvas, null)
      : resolveCanvas(null, sceneGeometry && sceneGeometry.canvas ? sceneGeometry.canvas : fallbackCanvas);
    var W = canvas[0];
    var H = canvas[1];
    // Already-normalized pixel geometry from an earlier geometryAt() call: do not re-normalize.
    if (sceneGeometry && sceneGeometry.__px_geometry === true &&
        Array.isArray(sceneGeometry.canvas) &&
        sceneGeometry.canvas[0] === W && sceneGeometry.canvas[1] === H) {
      return sceneGeometry;
    }
    var entry = null;

    if (sceneGeometry && Array.isArray(sceneGeometry.timeline) && sceneGeometry.timeline.length) {
      var tl = sceneGeometry.timeline;
      for (var i = 0; i < tl.length; i++) {
        var item = tl[i];
        if (!item) continue;
        var t0 = num(item.t0, 0);
        var t1 = num(item.t1, Infinity);
        if (sec >= t0 && sec < t1) {
          entry = item;
          break;
        }
      }
      if (!entry) {
        // Seek in a timeline gap or outside range: pick the nearest segment deterministically.
        var bestDist = Infinity;
        for (var g = 0; g < tl.length; g++) {
          var seg = tl[g];
          if (!seg) continue;
          var s0 = num(seg.t0, 0);
          var s1 = num(seg.t1, s0);
          var d = sec < s0 ? (s0 - sec) : (sec > s1 ? (sec - s1) : 0);
          if (d < bestDist) {
            bestDist = d;
            entry = seg;
          }
        }
      }
    } else if (sceneGeometry && (Array.isArray(sceneGeometry.faces) || Array.isArray(sceneGeometry.protected_regions) || sceneGeometry.letterbox_bars)) {
      entry = sceneGeometry;
    }

    var faces = [];
    var protectedRegions = [];
    var rawFaces = (entry && Array.isArray(entry.faces)) ? entry.faces : [];
    for (var f = 0; f < rawFaces.length; f++) {
      var fr = normToPxRect(rawFaces[f], W, H, 'face');
      if (fr) faces.push(fr);
    }
    var rawProtected = (entry && Array.isArray(entry.protected_regions)) ? entry.protected_regions : [];
    for (var p = 0; p < rawProtected.length; p++) {
      var pr = normToPxRect(rawProtected[p], W, H, rawProtected[p] && rawProtected[p].kind ? String(rawProtected[p].kind) : 'ui_focus');
      if (pr) protectedRegions.push(pr);
    }

    var rawBars = (entry && entry.letterbox_bars) || {};
    var bars = {
      top: normBarPx(rawBars.top, H),
      bottom: normBarPx(rawBars.bottom, H),
      left: normBarPx(rawBars.left, W),
      right: normBarPx(rawBars.right, W)
    };

    return {
      __px_geometry: true,
      canvas: [W, H],
      t: sec,
      faces: faces,
      protected_regions: protectedRegions,
      letterbox_bars: bars
    };
  }

  /* Character-width estimation aligned with RFC Layer 1 (CJK=1.0, Latin=0.52). */
  function estimateTextWidth(text, fontPx) {
    var s = String(text || '');
    var px = Math.max(1, num(fontPx, 36));
    var units = 0;
    for (var i = 0; i < s.length; i++) {
      var ch = s.charAt(i);
      if (ch === '\n') continue;
      if (/\s/.test(ch)) {
        units += 0.32;
      } else if (CJK_RE.test(ch)) {
        units += 1.0;
      } else if (/[A-ZMW@]/.test(ch)) {
        units += 0.62;
      } else {
        units += 0.52;
      }
    }
    return Math.ceil(units * px);
  }

  function estimateLines(text, fontPx, maxWidth) {
    var s = String(text || '').trim();
    if (!s) return 0;
    var w = Math.max(1, num(maxWidth, 1));
    var explicitLines = s.split(/\r?\n/);
    var total = 0;
    for (var i = 0; i < explicitLines.length; i++) {
      var line = explicitLines[i].trim();
      if (!line) continue;
      var lineW = estimateTextWidth(line, fontPx);
      total += Math.max(1, Math.ceil(lineW / w));
    }
    return Math.max(1, total);
  }

  function overlapArea(a, b) {
    if (!a || !b) return 0;
    var x0 = Math.max(a.x, b.x);
    var y0 = Math.max(a.y, b.y);
    var x1 = Math.min(a.x + a.w, b.x + b.w);
    var y1 = Math.min(a.y + a.h, b.y + b.h);
    if (x1 <= x0 || y1 <= y0) return 0;
    return (x1 - x0) * (y1 - y0);
  }

  function expandRect(r, pad, W, H) {
    var x0 = clamp(r.x - pad, 0, W);
    var y0 = clamp(r.y - pad, 0, H);
    var x1 = clamp(r.x + r.w + pad, 0, W);
    var y1 = clamp(r.y + r.h + pad, 0, H);
    return { x: x0, y: y0, w: Math.max(0, x1 - x0), h: Math.max(0, y1 - y0), kind: r.kind };
  }

  function clampToSafe(rect, safeRect) {
    var w = Math.min(Math.max(1, Math.round(rect.w)), safeRect.w);
    var h = Math.min(Math.max(1, Math.round(rect.h)), safeRect.h);
    var x = Math.round(clamp(rect.x, safeRect.x, safeRect.x + safeRect.w - w));
    var y = Math.round(clamp(rect.y, safeRect.y, safeRect.y + safeRect.h - h));
    return { x: x, y: y, w: w, h: h };
  }

  function rectInsideBand(rect, band) {
    if (!band || band.w <= 0 || band.h <= 0) return false;
    return rect.x >= band.x && rect.y >= band.y &&
      (rect.x + rect.w) <= (band.x + band.w) &&
      (rect.y + rect.h) <= (band.y + band.h);
  }

  function buildSafeRect(W, H, prefs) {
    var margin = Math.max(HARD_MIN_SAFE_MARGIN_PX, Math.round(num(prefs.safe_margin_px, Math.max(HARD_MIN_SAFE_MARGIN_PX, Math.round(Math.min(W, H) * 0.028)))));
    var extra = prefs.safe_area || {};
    var left = Math.max(margin, Math.round(num(extra.left, 0)));
    var right = Math.max(margin, Math.round(num(extra.right, 0)));
    var top = Math.max(margin, Math.round(num(extra.top, 0)));
    var bottom = Math.max(margin, Math.round(num(extra.bottom, 0)));
    var minDim = 64;
    if (left + right > W - minDim) {
      var maxHInset = Math.max(0, W - minDim);
      if (maxHInset >= 2 * margin) {
        var availExtraH = maxHInset - 2 * margin;
        var exL = Math.max(0, left - margin);
        var exR = Math.max(0, right - margin);
        var exHSum = exL + exR;
        left = margin + (exHSum > 0 ? Math.floor(exL * availExtraH / exHSum) : 0);
        right = margin + (availExtraH - (left - margin));
      } else {
        var hSum = left + right;
        left = Math.floor(left * maxHInset / hSum);
        right = maxHInset - left;
      }
    }
    if (top + bottom > H - minDim) {
      var maxVInset = Math.max(0, H - minDim);
      if (maxVInset >= 2 * margin) {
        var availExtraV = maxVInset - 2 * margin;
        var exT = Math.max(0, top - margin);
        var exB = Math.max(0, bottom - margin);
        var exVSum = exT + exB;
        top = margin + (exVSum > 0 ? Math.floor(exT * availExtraV / exVSum) : 0);
        bottom = margin + (availExtraV - (top - margin));
      } else {
        var vSum = top + bottom;
        top = Math.floor(top * maxVInset / vSum);
        bottom = maxVInset - top;
      }
    }
    var w = Math.max(1, W - left - right);
    var h = Math.max(1, H - top - bottom);
    return { x: left, y: top, w: w, h: h, margin: margin };
  }

  function scoreCandidate(rect, obstacles, gapPx, W, H, prefRank, anchorDist, inLetterbox) {
    var weightedPenalty = 0;
    var rawOverlap = 0;
    for (var i = 0; i < obstacles.length; i++) {
      var obs = obstacles[i];
      var area = overlapArea(rect, obs);
      if (area > 0) {
        rawOverlap += area;
        var weight = OBSTACLE_WEIGHTS[obs.kind] || 600;
        weightedPenalty += area * weight;
      } else if (gapPx > 0) {
        var padded = expandRect(obs, gapPx, W, H);
        var padArea = overlapArea(rect, padded);
        if (padArea > 0) {
          var softWeight = (OBSTACLE_WEIGHTS[obs.kind] || 600) * 0.02;
          weightedPenalty += padArea * softWeight;
        }
      }
    }
    var letterboxBonus = inLetterbox ? -60 : 0;
    return {
      score: weightedPenalty + prefRank * 25 + anchorDist * 0.15 + letterboxBonus,
      overlap_area: Math.round(rawOverlap),
      weighted_penalty: weightedPenalty
    };
  }

  function anchorPosition(anchor, boxW, boxH, safeRect, bars, W, H) {
    var cx = safeRect.x + Math.round((safeRect.w - boxW) / 2);
    var cy = safeRect.y + Math.round((safeRect.h - boxH) / 2);
    var topY = safeRect.y;
    var bottomY = safeRect.y + safeRect.h - boxH;
    var leftX = safeRect.x;
    var rightX = safeRect.x + safeRect.w - boxW;

    // Prefer centering inside letterbox bars when available and tall enough.
    if (bars.top >= boxH + safeRect.margin && (anchor === 'top_center' || anchor === 'top_left' || anchor === 'top_right' || anchor === 'top_band')) {
      topY = Math.max(safeRect.y, Math.round((bars.top - boxH) / 2));
    }
    if (bars.bottom >= boxH + safeRect.margin && (anchor === 'bottom_center' || anchor === 'bottom_left' || anchor === 'bottom_right' || anchor === 'split_2col')) {
      bottomY = Math.min(safeRect.y + safeRect.h - boxH, H - bars.bottom + Math.round((bars.bottom - boxH) / 2));
    }

    switch (anchor) {
      case 'top_center':
      case 'top_band':
        return { x: cx, y: topY };
      case 'top_left':
        return { x: leftX, y: topY };
      case 'top_right':
        return { x: rightX, y: topY };
      case 'left_vertical':
        return { x: leftX, y: Math.max(safeRect.y, Math.round(H * 0.18)) };
      case 'right_vertical':
        return { x: rightX, y: Math.max(safeRect.y, Math.round(H * 0.18)) };
      case 'bottom_left':
        return { x: leftX, y: bottomY };
      case 'bottom_right':
        return { x: rightX, y: bottomY };
      case 'bottom_center':
      case 'split_2col':
      default:
        return { x: cx, y: bottomY };
    }
  }

  function dedupePush(list, seen, cand) {
    var key = cand.x + ',' + cand.y + ',' + cand.w + ',' + cand.h + ',' + (cand.mode || '');
    if (seen[key]) return;
    seen[key] = true;
    list.push(cand);
  }

  function shouldDegradeSplit2Col(subBox, effectiveBoxW, fontPx, minFontPx, maxTotalLines) {
    if (!subBox) return { degrade: false, reason: null, fittedFontPx: fontPx };
    if (subBox.fits_split === false) {
      return { degrade: true, reason: 'explicit_split_overflow', fittedFontPx: fontPx };
    }
    var colGap = Math.max(16, Math.round(num(subBox.col_gap_px, 24)));
    var colW = subBox.col_w ? Math.min(effectiveBoxW, Math.round(num(subBox.col_w, 0))) : Math.floor((effectiveBoxW - colGap) / 2);
    if (colW < 180) {
      return { degrade: true, reason: 'narrow_col_width', fittedFontPx: fontPx };
    }
    var pText = subBox.primaryText !== undefined ? subBox.primaryText : (subBox.primary_text || '');
    var sText = subBox.secondaryText !== undefined ? subBox.secondaryText : (subBox.secondary_text || '');
    if (pText || sText) {
      var maxPerCol = Math.max(1, Math.round(num(subBox.max_lines_per_col, 2)));
      var pLinesMin = pText ? estimateLines(pText, minFontPx, colW) : 0;
      var sLinesMin = sText ? estimateLines(sText, Math.max(20, Math.round(minFontPx * 0.85)), colW) : 0;
      if (pLinesMin > maxPerCol || sLinesMin > maxPerCol || (pLinesMin + sLinesMin) > maxTotalLines + 1) {
        return { degrade: true, reason: 'narrow_col_overflow', fittedFontPx: fontPx };
      }
      // Fit the returned font size to the selected split column width (never below minFontPx).
      var fitted = minFontPx;
      for (var sz = fontPx; sz >= minFontPx; sz -= 2) {
        var pl = pText ? estimateLines(pText, sz, colW) : 0;
        var sl = sText ? estimateLines(sText, Math.max(20, Math.round(sz * 0.85)), colW) : 0;
        if (pl <= maxPerCol && sl <= maxPerCol && (pl + sl) <= maxTotalLines + 1) {
          fitted = sz;
          break;
        }
      }
      return { degrade: false, reason: null, fittedFontPx: fitted };
    }
    return { degrade: false, reason: null, fittedFontPx: fontPx };
  }

  function resolveSubtitle(prefs, geom, safeRect, subBox, obstacles) {
    if (!subBox || num(subBox.w, 0) <= 0 || num(subBox.h, 0) <= 0) return null;
    var W = geom.canvas[0];
    var H = geom.canvas[1];
    var bars = geom.letterbox_bars;
    var isLandscape = W > H;
    var gapPx = Math.max(8, Math.round(num(prefs.gap_px, 16)));
    var minFontPx = Math.max(18, Math.round(num(subBox.min_font_px, num(prefs.min_font_px, isLandscape ? 28 : 34))));
    var fontPx = Math.max(minFontPx, Math.round(num(subBox.font_px, num(prefs.font_px, isLandscape ? 42 : 48))));
    var maxTotalLines = Math.max(2, Math.round(num(subBox.max_total_lines, num(prefs.max_total_lines, 3))));

    var prefList = Array.isArray(prefs.subtitle_pref)
      ? prefs.subtitle_pref.slice()
      : [prefs.subtitle_pref || 'bottom_center'];
    if (prefList.indexOf('bottom_center') < 0) prefList.push('bottom_center');
    if (prefList.indexOf('bottom_left') < 0) prefList.push('bottom_left');
    if (prefList.indexOf('top_center') < 0) prefList.push('top_center');

    var requestedSplit = prefList[0] === 'split_2col';
    var mode = requestedSplit ? 'split_2col' : 'stacked_full';
    var degraded = false;
    var degradeReason = null;

    var boxW = Math.min(safeRect.w, Math.round(num(subBox.w, Math.round(W * num(prefs.subtitle_box_width_ratio, 0.86)))));
    var boxH = Math.min(safeRect.h, Math.round(num(subBox.h, 120)));

    if (requestedSplit) {
      var check = shouldDegradeSplit2Col(subBox, boxW, fontPx, minFontPx, maxTotalLines);
      if (check.degrade) {
        mode = 'stacked_full';
        degraded = true;
        degradeReason = check.reason;
        boxW = Math.min(safeRect.w, Math.round(W * num(prefs.full_width_ratio, 0.86)));
        boxH = Math.min(safeRect.h, Math.round(num(subBox.stacked_h, Math.round(boxH * 1.15))));
      } else {
        fontPx = check.fittedFontPx;
      }
    }

    var bottomBand = bars.bottom > 0 ? { x: safeRect.x, y: H - bars.bottom, w: safeRect.w, h: bars.bottom } : null;
    var topBand = bars.top > 0 ? { x: safeRect.x, y: 0, w: safeRect.w, h: bars.top } : null;
    var primaryAnchor = anchorPosition(prefList[0], boxW, boxH, safeRect, bars, W, H);

    var candidates = [];
    var seen = Object.create(null);

    function addCand(rawX, rawY, rawW, rawH, anchor, prefRank, candMode, candDegraded, candReason, candFontPx) {
      var clamped = clampToSafe({ x: rawX, y: rawY, w: rawW, h: rawH }, safeRect);
      dedupePush(candidates, seen, {
        x: clamped.x,
        y: clamped.y,
        w: clamped.w,
        h: clamped.h,
        anchor: anchor,
        prefRank: prefRank,
        mode: candMode || mode,
        degraded: candDegraded !== undefined ? candDegraded : degraded,
        degrade_reason: candReason !== undefined ? candReason : degradeReason,
        font_px: candFontPx !== undefined ? candFontPx : fontPx
      });
    }

    // A visual lower-third reserve is a preference, never a hard exclusion.
    // Keep the natural anchors so detected obstacles always have an escape route.
    var bottomInset = num(subBox.preferred_bottom_px, 0);
    if (bottomInset > 0 && /^(bottom_(left|center|right)|split_2col)$/.test(prefList[0])) {
      var raisedY = Math.max(safeRect.y, H - bottomInset - boxH);
      if (raisedY < primaryAnchor.y) {
        primaryAnchor.y = raisedY;
        addCand(primaryAnchor.x, raisedY, boxW, boxH, prefList[0], 0);
      }
    }

    // 1. Preferred anchors
    for (var i = 0; i < prefList.length; i++) {
      var a = prefList[i];
      var pos = anchorPosition(a, boxW, boxH, safeRect, bars, W, H);
      addCand(pos.x, pos.y, boxW, boxH, a, i);
    }

    // 2. Horizontal escape into free corridors between bottom-band obstacles (faces, pip_speaker, name_strap, etc.)
    var minReadableW = Math.min(boxW, Math.max(Math.round(safeRect.w * 0.48), 320));
    var defaultBottomY = anchorPosition('bottom_center', boxW, boxH, safeRect, bars, W, H).y;
    var bottomBandObs = [];
    for (var k = 0; k < obstacles.length; k++) {
      var o = obstacles[k];
      if (o.y + o.h >= defaultBottomY - gapPx && o.y <= defaultBottomY + boxH + gapPx) {
        bottomBandObs.push({ x0: Math.max(safeRect.x, o.x - gapPx), x1: Math.min(safeRect.x + safeRect.w, o.x + o.w + gapPx) });
      }
    }
    if (bottomBandObs.length) {
      bottomBandObs.sort(function (a, b) { return a.x0 - b.x0; });
      var merged = [bottomBandObs[0]];
      for (var m = 1; m < bottomBandObs.length; m++) {
        var prevObs = merged[merged.length - 1];
        if (bottomBandObs[m].x0 <= prevObs.x1) {
          prevObs.x1 = Math.max(prevObs.x1, bottomBandObs[m].x1);
        } else {
          merged.push(bottomBandObs[m]);
        }
      }
      var pText = subBox.primaryText !== undefined ? subBox.primaryText : (subBox.primary_text || '');
      var sText = subBox.secondaryText !== undefined ? subBox.secondaryText : (subBox.secondary_text || '');
      var maxPrimaryLines = sText ? 2 : maxTotalLines;
      var cursorX = safeRect.x;
      var safeRightX = safeRect.x + safeRect.w;
      for (var cIdx = 0; cIdx <= merged.length; cIdx++) {
        var segEnd = cIdx < merged.length ? merged[cIdx].x0 : safeRightX;
        var corridorW = Math.floor(segEnd - cursorX);
        if (corridorW >= minReadableW) {
          var fitW = Math.min(boxW, corridorW);
          var candFont = fontPx;
          var candH = boxH;
          if (fitW < boxW && (pText || sText)) {
            var innerW = Math.max(64, fitW - 32);
            candFont = minFontPx;
            for (var sz = fontPx; sz >= minFontPx; sz -= 2) {
              if (!pText || estimateLines(pText, sz, innerW) <= maxPrimaryLines) {
                candFont = sz;
                break;
              }
            }
            var pL = pText ? estimateLines(pText, candFont, innerW) : 0;
            var sFont = Math.max(Math.round(minFontPx * 0.82), Math.round(candFont * 0.72));
            var sL = sText ? estimateLines(sText, sFont, innerW) : 0;
            candH = Math.min(safeRect.h, Math.max(boxH, Math.round(pL * candFont * 1.32 + sL * sFont * 1.32 + (sL ? 28 : 20))));
          }
          var candY = Math.max(safeRect.y, Math.min(defaultBottomY, safeRect.y + safeRect.h - candH));
          var centeredX = cursorX + Math.round((corridorW - fitW) / 2);
          var anchorTag = cursorX === safeRect.x ? 'bottom_left' : (segEnd === safeRightX ? 'bottom_right' : 'bottom_center');
          addCand(cursorX, candY, fitW, candH, anchorTag, 1, 'stacked_full', requestedSplit || degraded, requestedSplit ? 'obstacle_collision' : degradeReason, candFont);
          addCand(centeredX, candY, fitW, candH, anchorTag, 1, 'stacked_full', requestedSplit || degraded, requestedSplit ? 'obstacle_collision' : degradeReason, candFont);
        }
        if (cIdx < merged.length) cursorX = Math.max(cursorX, merged[cIdx].x1);
      }
    }
    for (var k2 = 0; k2 < obstacles.length; k2++) {
      var obs = obstacles[k2];
      // 3. Vertical escape directly above lower obstacles (burned_caption, name_strap, low faces)
      var aboveY = obs.y - gapPx - boxH;
      if (aboveY >= safeRect.y) {
        addCand(primaryAnchor.x, aboveY, boxW, boxH, 'above_' + obs.kind, 2);
        addCand(safeRect.x, aboveY, boxW, boxH, 'above_' + obs.kind, 3);
      }
      // Vertical escape directly below upper obstacles
      var belowY = obs.y + obs.h + gapPx;
      if (belowY + boxH <= safeRect.y + safeRect.h) {
        addCand(primaryAnchor.x, belowY, boxW, boxH, 'below_' + obs.kind, 4);
      }
    }

    // 4. Fine vertical scan across safe canvas (guaranteed to find zero-overlap band if one exists)
    var stepY = Math.max(20, Math.round(H * 0.025));
    var scanXs = [
      safeRect.x + Math.round((safeRect.w - boxW) / 2),
      safeRect.x,
      safeRect.x + safeRect.w - boxW
    ];
    for (var sy = safeRect.y + safeRect.h - boxH; sy >= safeRect.y; sy -= stepY) {
      for (var sx = 0; sx < scanXs.length; sx++) {
        addCand(scanXs[sx], sy, boxW, boxH, sy > H * 0.5 ? 'bottom_scan' : 'top_scan', 5 + sx);
      }
    }

    var best = null;
    for (var c = 0; c < candidates.length; c++) {
      var cand = candidates[c];
      var inBar = rectInsideBand(cand, bottomBand) || rectInsideBand(cand, topBand);
      var dist = Math.hypot((cand.x + cand.w / 2) - (primaryAnchor.x + boxW / 2), (cand.y + cand.h / 2) - (primaryAnchor.y + boxH / 2));
      var evalRes = scoreCandidate(cand, obstacles, gapPx, W, H, cand.prefRank, dist, inBar);
      if (!best || evalRes.score < best.score) {
        best = {
          x: cand.x,
          y: cand.y,
          w: cand.w,
          h: cand.h,
          anchor: cand.anchor,
          mode: cand.mode,
          degraded: cand.degraded,
          degrade_reason: cand.degrade_reason,
          font_px: cand.font_px,
          overlap_area: evalRes.overlap_area,
          in_letterbox: inBar,
          score: evalRes.score
        };
      }
    }

    if (!best) return null;
    delete best.score;
    return best;
  }

  function resolveTitle(prefs, geom, safeRect, titleBox, obstacles) {
    if (!titleBox || num(titleBox.w, 0) <= 0 || num(titleBox.h, 0) <= 0) return null;
    var W = geom.canvas[0];
    var H = geom.canvas[1];
    var bars = geom.letterbox_bars;
    var gapPx = Math.max(8, Math.round(num(prefs.gap_px, 16)));
    var prefList = (Array.isArray(prefs.title_pref) && prefs.title_pref.length)
      ? prefs.title_pref.slice()
      : ['top_center', 'top_left', 'top_right', 'left_vertical'];

    var boxW = Math.min(safeRect.w, Math.round(num(titleBox.w, Math.round(W * 0.72))));
    var boxH = Math.min(safeRect.h, Math.round(num(titleBox.h, 96)));
    var vertW = Math.min(safeRect.w, Math.round(num(titleBox.vertical_w, Math.min(boxH, Math.round(W * 0.14)))));
    var vertH = Math.min(safeRect.h, Math.round(num(titleBox.vertical_h, Math.min(boxW, Math.round(H * 0.55)))));

    var topBand = bars.top > 0 ? { x: safeRect.x, y: 0, w: safeRect.w, h: bars.top } : null;
    var leftBand = bars.left > 0 ? { x: 0, y: safeRect.y, w: bars.left, h: safeRect.h } : null;
    var rightBand = bars.right > 0 ? { x: W - bars.right, y: safeRect.y, w: bars.right, h: safeRect.h } : null;

    var primaryAnchor = anchorPosition(prefList[0], boxW, boxH, safeRect, bars, W, H);
    var candidates = [];
    var seen = Object.create(null);

    function addCand(rawX, rawY, rawW, rawH, anchor, prefRank) {
      var clamped = clampToSafe({ x: rawX, y: rawY, w: rawW, h: rawH }, safeRect);
      dedupePush(candidates, seen, {
        x: clamped.x,
        y: clamped.y,
        w: clamped.w,
        h: clamped.h,
        anchor: anchor,
        prefRank: prefRank
      });
    }

    for (var i = 0; i < prefList.length; i++) {
      var a = prefList[i];
      var isVert = a === 'left_vertical' || a === 'right_vertical';
      var cw = isVert ? vertW : boxW;
      var ch = isVert ? vertH : boxH;
      var pos = anchorPosition(a, cw, ch, safeRect, bars, W, H);
      addCand(pos.x, pos.y, cw, ch, a, i);
    }

    // Horizontal & vertical escapes around upper obstacles (title_burnin, high faces)
    for (var k = 0; k < obstacles.length; k++) {
      var obs = obstacles[k];
      var belowY = obs.y + obs.h + gapPx;
      if (belowY + boxH <= safeRect.y + safeRect.h) {
        addCand(primaryAnchor.x, belowY, boxW, boxH, 'below_' + obs.kind, prefList.length + 1);
      }
      var aboveY = obs.y - gapPx - boxH;
      if (aboveY >= safeRect.y) {
        addCand(primaryAnchor.x, aboveY, boxW, boxH, 'above_' + obs.kind, prefList.length + 1);
      }
      var leftAvail = Math.floor(obs.x - gapPx - safeRect.x);
      if (leftAvail >= Math.round(boxW * 0.55)) {
        addCand(safeRect.x, safeRect.y, Math.min(boxW, leftAvail), boxH, 'top_left', prefList.length + 2);
      }
      var rightStart = obs.x + obs.w + gapPx;
      var rightAvail = Math.floor((safeRect.x + safeRect.w) - rightStart);
      if (rightAvail >= Math.round(boxW * 0.55)) {
        addCand(rightStart, safeRect.y, Math.min(boxW, rightAvail), boxH, 'top_right', prefList.length + 2);
      }
    }

    // Grid scan over upper 60% as guaranteed fallback
    var stepY = Math.max(20, Math.round(H * 0.03));
    var maxScanY = Math.min(safeRect.y + safeRect.h - boxH, Math.round(H * 0.6));
    var scanXs = [
      safeRect.x + Math.round((safeRect.w - boxW) / 2),
      safeRect.x,
      safeRect.x + safeRect.w - boxW
    ];
    for (var sy = safeRect.y; sy <= maxScanY; sy += stepY) {
      for (var sx = 0; sx < scanXs.length; sx++) {
        addCand(scanXs[sx], sy, boxW, boxH, 'top_scan', prefList.length + 3 + sx);
      }
    }

    var best = null;
    for (var c = 0; c < candidates.length; c++) {
      var cand = candidates[c];
      var inBar = rectInsideBand(cand, topBand) || rectInsideBand(cand, leftBand) || rectInsideBand(cand, rightBand);
      var dist = Math.hypot((cand.x + cand.w / 2) - (primaryAnchor.x + boxW / 2), (cand.y + cand.h / 2) - (primaryAnchor.y + boxH / 2));
      var evalRes = scoreCandidate(cand, obstacles, gapPx, W, H, cand.prefRank, dist, inBar);
      if (!best || evalRes.score < best.score) {
        best = {
          x: cand.x,
          y: cand.y,
          w: cand.w,
          h: cand.h,
          anchor: cand.anchor,
          overlap_area: evalRes.overlap_area,
          in_letterbox: inBar,
          score: evalRes.score
        };
      }
    }

    if (!best) return null;
    delete best.score;
    return best;
  }

  function occupiedRectsFromResolved(resolved) {
    var out = [];
    if (!resolved) return out;
    if (resolved.title && resolved.title.w > 0 && resolved.title.h > 0) {
      out.push({ slot: 'hook', x: resolved.title.x, y: resolved.title.y, w: resolved.title.w, h: resolved.title.h });
    }
    if (resolved.subtitle && resolved.subtitle.w > 0 && resolved.subtitle.h > 0) {
      out.push({ slot: 'caption', x: resolved.subtitle.x, y: resolved.subtitle.y, w: resolved.subtitle.w, h: resolved.subtitle.h });
    }
    return out;
  }

  function resolve(prefs, geometryAtT, measuredBoxes) {
    prefs = prefs || {};
    measuredBoxes = measuredBoxes || {};
    var t = num(prefs.t, geometryAtT && geometryAtT.t !== undefined ? geometryAtT.t : 0);
    var geom = geometryAt(geometryAtT, t, prefs.canvas, Array.isArray(prefs.canvas) ? prefs.canvas : null);
    var canvas = geom.canvas;
    var safeRect = buildSafeRect(canvas[0], canvas[1], prefs);

    var obstacles = [];
    for (var i = 0; i < geom.faces.length; i++) obstacles.push(geom.faces[i]);
    for (var j = 0; j < geom.protected_regions.length; j++) obstacles.push(geom.protected_regions[j]);

    // Place subtitle first (prime reading zone), then place title avoiding subtitle too.
    var subtitle = resolveSubtitle(prefs, geom, safeRect, measuredBoxes.subtitle, obstacles);
    var titleObstacles = obstacles.slice();
    if (subtitle) {
      titleObstacles.push({ x: subtitle.x, y: subtitle.y, w: subtitle.w, h: subtitle.h, kind: 'placed_slot' });
    }
    var title = resolveTitle(prefs, geom, safeRect, measuredBoxes.title, titleObstacles);

    var result = {
      canvas: [canvas[0], canvas[1]],
      safe_rect: { x: safeRect.x, y: safeRect.y, w: safeRect.w, h: safeRect.h },
      title: title,
      subtitle: subtitle,
      occupied_rects: []
    };
    result.occupied_rects = occupiedRectsFromResolved(result);
    result.occupiedRects = function () {
      return result.occupied_rects.map(function (r) {
        return { slot: r.slot, x: r.x, y: r.y, w: r.w, h: r.h };
      });
    };
    return result;
  }

  return {
    resolve: resolve,
    geometryAt: geometryAt,
    estimateTextWidth: estimateTextWidth,
    estimateLines: estimateLines,
    clampToSafe: clampToSafe,
    overlapArea: overlapArea,
    occupiedRects: occupiedRectsFromResolved
  };
});
