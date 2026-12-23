/* Editorial 16:9 Landscape Documentary Template (1920x1080).
   Pure deterministic renderFrame(t): quiet-luxury lower-third eyebrow (0.25s-3.6s)
   and high-legibility bottom cinema subtitles with zero face obstruction. */
(function () {
  var data = null;

  function norm(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9\u4e00-\u9fff]+/g, "");
  }

  function joinSegments(segs) {
    var out = "";
    for (var i = 0; i < segs.length; i++) {
      var part = String((segs[i] && segs[i].s) || "").trim();
      if (!part) continue;
      if (!out) {
        out = part;
        continue;
      }
      var last = out.charAt(out.length - 1);
      var first = part.charAt(0);
      var needsSpace = /[A-Za-z0-9.,!?;:'"\u201d\u2019)\]]/.test(last) && /[A-Za-z0-9'"\u201c\u2018(\[]/.test(first);
      out += (needsSpace ? " " : "") + part;
    }
    return out.trim();
  }

  function cues() {
    if (!data) return [];
    if (data.moments && data.moments.length) {
      return data.moments.map(function (m) {
        var zh = joinSegments(m.zh || []);
        var en = (m.en || []).map(function (tok) { return tok.w || ""; }).join(" ").trim();
        return { t0: m.t0, t1: m.t1, primary: zh || en, secondary: zh && en ? en : "" };
      });
    }
    var words = data.words || [];
    var fps = data.fps || 30;
    return words.map(function (w) {
      var primary = String(w.text || "").replace(/\s+/g, " ").trim();
      var secondary = String(w.original || "").replace(/\s+/g, " ").trim();
      if (norm(primary) === norm(secondary)) secondary = "";
      return {
        t0: (w.start_frame || 0) / fps,
        t1: (w.end_frame || 0) / fps,
        primary: primary,
        secondary: secondary
      };
    });
  }

  function openingSubtitleNorm(list) {
    var parts = [];
    for (var i = 0; i < list.length; i++) {
      if (list[i].t0 < 4.5 && list[i].t1 > 0) {
        parts.push(list[i].primary || "", list[i].secondary || "");
      }
    }
    return norm(parts.join(" "));
  }

  function textOf(val) {
    if (!val) return "";
    if (typeof val === "string") return val.replace(/\s+/g, " ").trim();
    if (Array.isArray(val)) return val.map(textOf).filter(Boolean).join(" ").trim();
    if (typeof val === "object") {
      return textOf(val.lines || val.title_lines || val.text || val.title || "");
    }
    return "";
  }

  function lowerThirdText(list) {
    if (!data) return { kicker: "", title: "" };
    var title = textOf(data.title_lines) || textOf(data.hook) || textOf(data.title) || textOf(data.deck);
    var hookObj = (data.hook && typeof data.hook === "object") ? data.hook : null;
    var kicker = textOf(data.kicker) || (hookObj ? textOf(hookObj.kicker) : "") || textOf(data.deck);
    if (kicker && norm(kicker) === norm(title)) kicker = "";
    if (!title && !kicker) return { kicker: "", title: "" };
    var openSub = openingSubtitleNorm(list);
    var nTitle = norm(title);
    if (nTitle && openSub && (openSub.indexOf(nTitle) !== -1 || nTitle.indexOf(openSub) !== -1)) {
      // Avoid duplicating opening spoken subtitle inside the lower-third.
      return { kicker: "", title: "" };
    }
    return { kicker: kicker || "FEATURE", title: title };
  }

  function clamp01(v) {
    return v < 0 ? 0 : (v > 1 ? 1 : v);
  }

  function easeOutCubic(v) {
    var inv = 1 - clamp01(v);
    return 1 - inv * inv * inv;
  }

  window.setData = function (payload) {
    data = payload || {};
    var list = cues();
    var lt = lowerThirdText(list);
    var kNode = document.getElementById("lt-kicker");
    var tNode = document.getElementById("lt-title");
    if (kNode) kNode.textContent = lt.kicker;
    if (tNode) tNode.textContent = lt.title;
  };

  function isCaptionOnly() {
    return !!(data && data.automotion && data.automotion.mode === "caption_only");
  }

  window.renderFrame = function (t) {
    var time = Number(t) || 0;
    var list = cues();
    var captionOnly = isCaptionOnly();

    var ltNode = document.getElementById("lower-third");
    var tNode = document.getElementById("lt-title");
    var ltAlphaStr = "0";
    if (ltNode) {
      var hasLt = !captionOnly && Boolean(tNode && tNode.textContent);
      ltNode.style.visibility = captionOnly ? "hidden" : "";
      if (!hasLt || time < 0.25 || time > 3.65) {
        ltNode.style.opacity = "0";
        ltNode.style.transform = "translate3d(0, 10px, 0)";
      } else {
        var fadeIn = easeOutCubic((time - 0.25) / 0.35);
        var fadeOut = time > 3.2 ? (1 - clamp01((time - 3.2) / 0.45)) : 1;
        var alpha = fadeIn * fadeOut;
        var dy = (1 - fadeIn) * 10;
        ltAlphaStr = alpha.toFixed(3);
        ltNode.style.opacity = ltAlphaStr;
        ltNode.style.transform = "translate3d(0, " + dy.toFixed(1) + "px, 0)";
      }
    }

    var active = null;
    for (var i = 0; i < list.length; i++) {
      if (time >= list[i].t0 && time < list[i].t1) {
        active = list[i];
        break;
      }
    }
    var pText = active ? active.primary : "";
    var sText = active ? active.secondary : "";
    var pNode = document.getElementById("primary");
    var sNode = document.getElementById("secondary");
    if (pNode) pNode.textContent = pText;
    if (sNode) sNode.textContent = sText;
    var baseHash = "el|" + ltAlphaStr + "|" + pText + "|" + sText;
    return captionOnly ? "caption_only|" + baseHash : baseHash;
  };

  window.occupiedRects = function () {
    var rects = [];
    var ids = isCaptionOnly() ? ["cap"] : ["lower-third", "cap"];
    for (var i = 0; i < ids.length; i++) {
      var el = document.getElementById(ids[i]);
      if (!el) continue;
      var style = window.getComputedStyle ? getComputedStyle(el) : null;
      if (style && (style.display === "none" || style.visibility === "hidden" || parseFloat(style.opacity || "1") <= 0.01)) continue;
      var r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        rects.push({ slot: ids[i], x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) });
      }
    }
    return rects;
  };
})();
