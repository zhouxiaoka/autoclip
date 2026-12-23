/* 杂志风，1080×1920。大标题只在封面上，成片不烧杂志标题。
   中文按短语做卡拉 OK：没说到 38%，说到变纸白并扫一条黄油下划线。
   一个时刻最多一个倾斜的衬线金句。英文按词从暗到黄油再到纸白。
   刊头（deck）和署名还在。renderFrame(t) 只由 t 决定。 */
(function () {
  var data = null;
  var seenMoment = null;

  function esc(value) {
    return String(value).replace(/[&<>]/g, function (ch) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;"}[ch];
    });
  }

  function lines() {
    // The magazine headline is the cover title. The clip does not burn it.
    return [];
  }

  function moments() {
    if (data.moments && data.moments.length) return data.moments;
    var words = data.words || [];
    var built = [];
    for (var i = 0; i < words.length; i++) {
      var word = words[i];
      var t0 = word.start_frame / data.fps;
      var t1 = word.end_frame / data.fps;
      var text = String(word.text || "").replace(/\n/g, "");
      built.push({
        t0: t0,
        t1: t1,
        speaker: word.speaker || "",
        zh: [{s: text, t0: t0, t1: t1, key: !!word.emphasis, acc: !!word.emphasis}],
        en: enFrom(String(word.original || ""), t0, t1)
      });
    }
    return built;
  }

  function enFrom(original, t0, t1) {
    var tokens = String(original || "").split(/\s+/).filter(Boolean);
    if (!tokens.length) return [];
    var weights = tokens.map(function (token) { return Math.max(token.length, 1); });
    var total = weights.reduce(function (sum, weight) { return sum + weight; }, 0);
    var span = Math.max(t1 - t0, 0.05);
    var cursor = t0;
    return tokens.map(function (token, index) {
      var dur = span * weights[index] / total;
      var row = {w: token, t0: cursor, t1: cursor + dur, key: false};
      cursor += dur;
      return row;
    });
  }

  function momentAt(t) {
    var list = moments();
    var found = null;
    for (var i = 0; i < list.length; i++) {
      if (t >= list[i].t0 && t < list[i].t1) found = list[i];
    }
    return found;
  }

  function lineWidth(node) {
    var display = node.style.display;
    var whiteSpace = node.style.whiteSpace;
    node.style.display = "inline-block";
    node.style.whiteSpace = "nowrap";
    var width = node.scrollWidth;
    node.style.display = display;
    node.style.whiteSpace = whiteSpace;
    var stroke = 0;
    if (window.getComputedStyle) {
      stroke = parseFloat(getComputedStyle(node).webkitTextStrokeWidth) || 0;
    }
    return width + stroke;
  }

  function faceReady(node, face) {
    if (!face || !document.fonts || !document.fonts.check) return true;
    var sample = String(node && node.textContent || "").replace(/\s+/g, " ").trim().slice(0, 32) || "Ag";
    try {
      if (document.fonts.check(face, sample)) return true;
    } catch (error) { /* older check() takes one argument */ }
    return !!document.fonts.check(face);
  }

  function ellipsisText(node, limit, gauge) {
    var box = gauge || node;
    var text = String(node.textContent || "").replace(/…$/, "");
    var parts = text.split(/\s+/).filter(Boolean);
    if (parts.length > 1) {
      while (parts.length > 1 && lineWidth(box) > limit) {
        parts.pop();
        node.textContent = parts.join(" ") + "…";
      }
    }
    text = String(node.textContent || "");
    var guard = 0;
    while (lineWidth(box) > limit && text.replace(/…$/, "").length > 1 && guard < 120) {
      text = text.replace(/…$/, "").slice(0, -1);
      node.textContent = text + "…";
      guard += 1;
    }
  }

  function trimTo(node, limit) {
    if (!node || typeof node.scrollWidth !== "number") return;
    if (lineWidth(node) <= limit) return;
    var kids = node.children;
    if (kids && kids.length && node.removeChild) {
      while (kids.length > 1 && lineWidth(node) > limit) node.removeChild(kids[kids.length - 1]);
      if (lineWidth(node) > limit && kids.length) ellipsisText(kids[kids.length - 1], limit, node);
      return;
    }
    ellipsisText(node, limit);
  }

  function fit(node, start, floor, step, limit, face, allowTrim) {
    if (!node || typeof node.scrollWidth !== "number") return;
    if (!faceReady(node, face)) {
      node.style.fontSize = start + "px";
      return;
    }
    var size = start;
    node.style.fontSize = size + "px";
    while (size > floor && lineWidth(node) > limit) {
      size -= step;
      node.style.fontSize = size + "px";
    }
    if (allowTrim) trimTo(node, limit);
  }

  function stateName(t, row) {
    if (t >= row.t1) return " past";
    if (t >= row.t0) return " now";
    return "";
  }

  function framesSince(t, t0) {
    return Math.floor((t - t0) * (data.fps || 30) + 1e-4);
  }

  function sweepAt(t, phrase) {
    return Math.min(100, 25 * (framesSince(t, phrase.t0) + 1));
  }

  // A slight pop as a new screen lands, settled by the fourth frame.
  var POP = [1.04, 1.025, 1.01];

  function popAt(moment, t) {
    var k = framesSince(t, moment.t0);
    return k >= 0 && k < POP.length ? POP[k] : 1;
  }

  function needsPhraseSpace(prevText, nextText) {
    if (!prevText || !nextText) return false;
    var left = prevText.charAt(prevText.length - 1);
    var right = nextText.charAt(0);
    if (/\s/.test(left) || /\s/.test(right)) return false;
    var cjk = /[\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uff00-\uffef]/;
    return !cjk.test(left) && !cjk.test(right);
  }

  function zhHtml(moment, t) {
    var html = "";
    var list = moment.zh || [];
    var prevText = "";
    for (var i = 0; i < list.length; i++) {
      var phrase = list[i];
      var state = stateName(t, phrase);
      // The preview sweeps the underline in over about 4 frames. Quarter steps keep the
      // capture to 3 extra frames per phrase; the hold shows the full bar.
      var sweep = state === " now" ? sweepAt(t, phrase) : 0;
      var text = String(phrase.s || "");
      if (needsPhraseSpace(prevText, text)) html += " ";
      prevText = text;
      var mark = phrase.acc ? String(phrase.hl || "") : "";
      var at = mark ? text.indexOf(mark) : -1;
      // Gold serif on a shorter emphasis only: 「AI其实是一块」 stays sans, 「五层蛋糕」 turns gold.
      // The whole caption in that face is a cover-style title (「走过弯路」), so it stays a caption.
      var partial = at >= 0 && mark.length < text.length;
      if (partial) {
        var open = '<span class="p' + state + '" style="--u:' + sweep + '%">';
        if (at > 0) html += open + esc(text.slice(0, at)) + "</span>";
        html += '<span class="p acc' + state + '" style="--u:' + sweep + '%">' + esc(mark) + "</span>";
        if (at + mark.length < text.length) html += open + esc(text.slice(at + mark.length)) + "</span>";
        continue;
      }
      html += '<span class="p' + state + '" style="--u:' + sweep + '%">' + esc(text) + "</span>";
    }
    return html;
  }

  function enHtml(moment, t) {
    var html = "";
    var list = moment.en || [];
    var prevText = "";
    for (var i = 0; i < list.length; i++) {
      var word = list[i];
      var text = String(word.w || "");
      if (needsPhraseSpace(prevText, text)) html += " ";
      prevText = text;
      html += '<span class="w' + stateName(t, word) + '">' + esc(text) + "</span>";
    }
    return html;
  }

  // #cap starts at y=1560; #prog is at y=1826 and #folio is at y=1842.
  // Keep #cap height <= 252px so wrapped Japanese/CJK lines never collide with #prog or #folio.
  var CAP_MAX_HEIGHT = 252;

  function fitCapHeight(cap, zh, en) {
    if (!cap || typeof cap.offsetHeight !== "number") return;
    if (en && en.style) en.style.marginTop = "";
    if (cap.offsetHeight <= CAP_MAX_HEIGHT) return;
    var zhSize = parseFloat(zh && zh.style && zh.style.fontSize) || 52;
    var enSize = parseFloat(en && en.style && en.style.fontSize) || 36;
    if (en && en.style && en.textContent) en.style.marginTop = "6px";
    var guard = 0;
    while (cap.offsetHeight > CAP_MAX_HEIGHT && (zhSize > 30 || enSize > 18) && guard < 24) {
      if (zhSize > 30) {
        zhSize = Math.max(30, zhSize - 2);
        zh.style.fontSize = zhSize + "px";
      }
      if (cap.offsetHeight > CAP_MAX_HEIGHT && en && en.textContent && enSize > 18) {
        enSize = Math.max(18, enSize - 2);
        en.style.fontSize = enSize + "px";
      }
      guard += 1;
    }
  }

  function isEnglishClip() {
    var lang = String((data && data.audience_language) || "").toLowerCase();
    if (lang === "zh" || lang.indexOf("zh-") === 0) return false;
    if (lang === "en" || lang.indexOf("en-") === 0) return true;
    var moments = (data && data.moments) || [];
    var sample = "";
    for (var i = 0; i < moments.length && sample.length < 120; i++) {
      var zh = moments[i].zh || [];
      for (var j = 0; j < zh.length; j++) sample += " " + String(zh[j].s || "");
    }
    return /[A-Za-z]/.test(sample) && !/[\u4e00-\u9fff]/.test(sample);
  }

  function formatTc(sec) {
    var total = Math.max(0, Math.round(Number(sec) || 0));
    var mins = Math.floor(total / 60);
    var secs = total % 60;
    return mins + ":" + (secs < 10 ? "0" + secs : String(secs));
  }

  function folioText() {
    var left = String(data.issue || "");
    var prefix = isEnglishClip() ? "CLIP " : "原片 ";
    var tc = String(data.src_start_tc || "").trim();
    if ((!tc || tc === "0:00" || tc === "00:00") && Number(data.T) > 0) {
      tc = formatTc(data.T);
    }
    if (tc) left = left ? left + " · " + prefix + tc : prefix + tc;
    return left;
  }

  var RIGHT_RAIL_AREAS = {
    douyin: 140,
    tiktok: 140,
    instagram_reels: 140,
    youtube_shorts: 140
  };

  function capRightInset() {
    var area = data && data.safe_area;
    return (area && RIGHT_RAIL_AREAS[area]) || 60;
  }

  function capWidth() {
    return 1080 - 60 - capRightInset();
  }

  function applySafeArea() {
    var cap = document.getElementById("cap");
    if (cap && cap.style) {
      cap.style.right = capRightInset() + "px";
    }
  }

  function isCaptionOnly() {
    return !!(data && data.automotion && data.automotion.mode === "caption_only");
  }

  function captionSafeTopPx() {
    var rect = data && data.automotion && data.automotion.caption_safe_rect;
    if (rect && typeof rect.y === "number" && rect.y >= 0 && rect.y <= 1) {
      return Math.max(1560, Math.round(rect.y * 1920));
    }
    return 1560;
  }

  function applyCaptionOnlyMode() {
    var hide = isCaptionOnly();
    var decorIds = ["scrim", "hook", "gloss", "num", "prog", "folio"];
    for (var i = 0; i < decorIds.length; i++) {
      var node = document.getElementById(decorIds[i]);
      if (node && node.style) node.style.display = hide ? "none" : "";
    }
    var cap = document.getElementById("cap");
    if (cap && cap.style) {
      cap.style.top = hide ? captionSafeTopPx() + "px" : "";
    }
  }

  function paintStatic() {
    var hookLines = lines();
    var html = "";
    for (var i = 0; i < hookLines.length && i < 2; i++) {
      html += '<span class="ln' + (hookLines[i][1] ? " acc" : "") + '">' + esc(hookLines[i][0]) + "</span>";
    }
    var block = document.getElementById("h-l");
    block.innerHTML = html;
    fitHook();
    document.getElementById("kick").textContent = data.deck || "";
    document.getElementById("trk").textContent = data.hook_trk || data.credit || "";
    document.getElementById("f-l").textContent = folioText();
    applySafeArea();
    applyCaptionOnlyMode();
  }

  window.setData = function (fill) {
    data = fill || {};
    seenMoment = null;
    paintStatic();
  };

  function fitHook() {
    var nodes = (document.getElementById("h-l").children) || [];
    for (var n = 0; n < nodes.length; n++) fit(nodes[n], 96, 60, 4, 960, '900 96px "Noto Serif SC"', true);
  }

  window.renderFrame = function (t) {
    applyCaptionOnlyMode();
    var captionOnly = isCaptionOnly();
    fitHook();
    var moment = momentAt(t);
    var zh = document.getElementById("zh");
    var en = document.getElementById("en");
    var limit = capWidth();
    var pop = 1;
    if (moment) {
      var mark = moment.t0 + ":" + (moment.zh || []).map(function (phrase) { return phrase.s; }).join("/");
      if (seenMoment !== mark) {
        seenMoment = mark;
        zh.style.fontSize = "";
        en.style.fontSize = "";
      }
      zh.innerHTML = zhHtml(moment, t);
      en.innerHTML = enHtml(moment, t);
      fit(zh, 52, 40, 2, limit, '500 52px "Noto Sans CJK SC"');
      pop = popAt(moment, t);
      fit(en, 36, 24, 2, limit, 'italic 36px "Instrument Serif"');
      fitCapHeight(document.getElementById("cap"), zh, en);
    } else {
      zh.innerHTML = "";
      en.innerHTML = "";
      seenMoment = null;
      pop = 1;
    }
    var gloss = document.getElementById("gloss");
    var index = Math.max(0, Math.floor(t * data.fps + 1e-4));
    var card = "";
    var step = -1;
    if (!captionOnly) {
      var cards = data.gloss || [];
      for (var i = 0; i < cards.length; i++) {
        if (index >= cards[i].start_frame && index < cards[i].end_frame) {
          card = cards[i].title || "";
          break;
        }
      }
      var number = data.number;
      if (number && index >= number.start_frame && index < number.end_frame) {
        var span = Math.max(1, number.end_frame - number.start_frame);
        var steps = number.steps || 8;
        var delta = index - number.start_frame;
        step = 0;
        while (step + 1 < steps && (step + 1) * span <= delta * steps) step += 1;
      } else if (number && index >= number.end_frame && index < (number.hold_frame || number.end_frame)) {
        step = (number.steps || 8) - 1;
      }
      document.getElementById("num").textContent = step < 0 || !number ? "" : String(Math.round(number.value * (step + 1) / (number.steps || 8))) + (number.unit || "");
    } else {
      document.getElementById("num").textContent = "";
    }
    gloss.textContent = card;
    zh.style.transformOrigin = "50% 60%";
    zh.style.transform = pop === 1 ? "" : "scale(" + pop + ")";
    var headline = captionOnly ? "" : lines().map(function (line) { return line[0]; }).join("\n");
    var baseHash = [headline, zh.innerHTML, en.innerHTML, card, String(step), pop.toFixed(3)].join("|");
    return captionOnly ? "caption_only|" + baseHash : baseHash;
  };

  window.occupiedRects = function (t) {
    var rects = [];
    var width = capWidth();
    var captionOnly = isCaptionOnly();
    if (!captionOnly) {
      var hookLines = lines();
      if (hookLines.length) rects.push({slot: "hook", x: 60, y: 1192, w: 960, h: 209});
      if (data.deck) rects.push({slot: "kicker", x: 60, y: 1115, w: 960, h: 44});
      if (data.hook_trk || data.credit) rects.push({slot: "credit", x: 60, y: 1443, w: 960, h: 22});
    }
    var moment = momentAt(t);
    var capTop = captionOnly ? Math.max(1565, captionSafeTopPx()) : 1565;
    if (moment) {
      rects.push({slot: "subtitle", x: 60, y: capTop, w: width, h: 61});
      if (moment.en && moment.en.length) rects.push({slot: "source", x: 60, y: capTop + 88, w: width, h: 34});
    }
    if (!captionOnly) {
      if (folioText()) rects.push({slot: "folio", x: 60, y: 1840, w: 960, h: 17});
      var index = Math.max(0, Math.floor(t * (data.fps || 30) + 1e-4));
      var cards = data.gloss || [];
      for (var i = 0; i < cards.length; i++) {
        if (index >= cards[i].start_frame && index < cards[i].end_frame) {
          rects.push({slot: "gloss", x: 60, y: 980, w: 420, h: 72});
          break;
        }
      }
    }
    return rects;
  };
})();
