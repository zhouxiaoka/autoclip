/* Shared deterministic SVG typography & easing kit for AutoClip HTML templates. */
(function (global) {
  'use strict';

  var mctx = document.createElement('canvas').getContext('2d');
  var SANS = "'ACSpace', Inter, Helvetica, sans-serif";
  var POSTER = "'ACAnton', Impact, sans-serif";
  var SERIF = "'ACInstrument', Georgia, serif";
  var SERIF_I = "'ACInstrumentItalic', 'ACInstrument', Georgia, serif";
  var PLAYFAIR = "'ACPlayfair', Georgia, serif";
  var PLAYFAIR_I = "'ACPlayfairItalic', 'ACPlayfair', Georgia, serif";
  var SCRIPT = "'ACPinyon', 'ACInstrument', cursive";
  var HAND = "'ACCaveat', cursive";
  var CINEMA = "'ACBarlowLight', 'Helvetica Neue', Arial, sans-serif";
  var BASE_STOPS = {
    the: 1, a: 1, an: 1, to: 1, of: 1, in: 1, on: 1, for: 1, and: 1, or: 1,
    is: 1, are: 1, was: 1, that: 1, with: 1, your: 1, you: 1, we: 1, it: 1, into: 1, from: 1
  };

  function esc(v) {
    return String(v || '').replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[c];
    });
  }

  function clamp01(x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }
  function easeOutQuint(x) { var p = clamp01(x); return 1 - Math.pow(1 - p, 5); }
  function easeOutCubic(x) { var p = clamp01(x); return 1 - Math.pow(1 - p, 3); }

  function spring(age, dur) {
    var p = clamp01(age / (dur || 0.28));
    return p >= 1 ? 1 : 1 - Math.exp(-7.5 * p) * Math.cos(9.5 * p);
  }

  function measureW(text, sz, weight, family, italic) {
    mctx.font = (italic ? 'italic ' : '') + (weight || 700) + ' ' + sz + 'px ' + (family || SANS);
    return Math.max(1, mctx.measureText(text).width);
  }

  function cueText(moment, lang) {
    if (!moment || !moment.zh || !moment.zh.length) return '';
    var parts = [];
    for (var i = 0; i < moment.zh.length; i++) {
      if (moment.zh[i] && moment.zh[i].s) parts.push(moment.zh[i].s);
    }
    return parts.join(lang === 'en' ? ' ' : '').trim();
  }

  function pickFocalIndex(words, extraStops) {
    for (var i = 0; i < words.length; i++) {
      if (/\d/.test(words[i])) return i;
    }
    var best = Math.max(0, words.length - 1), bestLen = -1;
    for (var j = 0; j < words.length; j++) {
      var clean = words[j].toLowerCase().replace(/[^a-z0-9]/g, '');
      var isStop = BASE_STOPS[clean] || (extraStops && extraStops[clean]);
      if (clean.length > bestLen && !isStop) {
        bestLen = clean.length;
        best = j;
      }
    }
    return best;
  }

  function wrapLines(text, maxW, sz, weight, family, maxLines) {
    var words = String(text || '').trim().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    var lines = [], cur = words[0];
    for (var i = 1; i < words.length; i++) {
      var cand = cur + ' ' + words[i];
      if (measureW(cand, sz, weight, family) <= maxW) {
        cur = cand;
      } else {
        lines.push(cur);
        cur = words[i];
        if (maxLines && lines.length >= maxLines - 1) {
          lines.push(words.slice(i).join(' '));
          return lines;
        }
      }
    }
    lines.push(cur);
    return lines;
  }

  function momentStart(m) { return (m && (m.t0 != null ? m.t0 : m.start)) || 0; }
  function momentEnd(m) { return (m && (m.t1 != null ? m.t1 : m.end)) || (momentStart(m) + 2.4); }

  function momentIndex(state, t, timelineFirst) {
    if (timelineFirst) {
      var tl = (state && (state.timeline || state.moments)) || [];
      for (var k = 0; k < tl.length; k++) {
        if (t >= tl[k].start && t < tl[k].end) return k;
      }
      return 0;
    }
    var list = (global.ACTemplate && global.ACTemplate.moments) ? global.ACTemplate.moments(state) : ((state && state.moments) || []);
    var idx = 0;
    for (var i = 0; i < list.length; i++) {
      var a = list[i].t0 != null ? list[i].t0 : list[i].start;
      var b = list[i].t1 != null ? list[i].t1 : list[i].end;
      if (t >= a && t < b) idx = i;
    }
    return idx;
  }

  function renderSvg(root, inner) {
    root.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920" viewBox="0 0 1080 1920">' + (inner || '') + '</svg>';
  }

  global.ACSvgKit = {
    SANS: SANS, POSTER: POSTER, SERIF: SERIF, SERIF_I: SERIF_I,
    PLAYFAIR: PLAYFAIR, PLAYFAIR_I: PLAYFAIR_I, SCRIPT: SCRIPT, HAND: HAND, CINEMA: CINEMA,
    esc: esc, clamp01: clamp01, easeOutQuint: easeOutQuint, easeOutCubic: easeOutCubic,
    spring: spring, measureW: measureW, cueText: cueText, pickFocalIndex: pickFocalIndex,
    wrapLines: wrapLines, momentStart: momentStart, momentEnd: momentEnd,
    momentIndex: momentIndex, renderSvg: renderSvg
  };
})(window);
