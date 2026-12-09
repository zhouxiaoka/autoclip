/* AutoMotion v8 ACBeat — Pure Deterministic Frame-Clock & Word-Beat Timeline SDK. */
(function (global) {
  'use strict';

  var _duration = 5.0;
  var _currentTime = 0.0;
  var _listeners = [];
  var _wordBeats = [];

  function clamp01(x) {
    var v = Number(x);
    if (v !== v || v <= 0) return 0;
    return v >= 1 ? 1 : v;
  }

  function lerp(a, b, p) {
    return Number(a) + (Number(b) - Number(a)) * clamp01(p);
  }

  function easeOutCubic(p) {
    var u = clamp01(p);
    var inv = 1 - u;
    return 1 - inv * inv * inv;
  }

  function easeInOutCubic(p) {
    var u = clamp01(p);
    if (u < 0.5) return 4 * u * u * u;
    var k = -2 * u + 2;
    return 1 - (k * k * k) * 0.5;
  }

  function easeOutQuart(p) {
    var u = clamp01(p);
    var inv = 1 - u;
    return 1 - inv * inv * inv * inv;
  }

  function easeOutExpo(p) {
    var u = clamp01(p);
    return u >= 1 ? 1 : 1 - Math.pow(2, -10 * u);
  }

  function spring(p, damping, stiffness) {
    var u = clamp01(p);
    if (u <= 0 || u >= 1) return u;
    var d = damping === undefined ? 7.5 : Number(damping);
    var s = stiffness === undefined ? 10.0 : Number(stiffness);
    return 1 - Math.exp(-d * u) * Math.cos(s * u);
  }

  function applyEasing(p, easing) {
    var u = clamp01(p);
    if (!easing || easing === 'linear') return u;
    if (typeof easing === 'function') return easing(u);
    if (easing === 'cubic' || easing === 'easeOutCubic') return easeOutCubic(u);
    if (easing === 'easeInOutCubic' || easing === 'inOutCubic') return easeInOutCubic(u);
    if (easing === 'quart' || easing === 'easeOutQuart') return easeOutQuart(u);
    if (easing === 'expo' || easing === 'easeOutExpo') return easeOutExpo(u);
    if (easing === 'spring') return spring(u);
    return easeOutCubic(u);
  }

  function progress(t, startSec, spanSec) {
    var cur = Number(t) || 0;
    var st = Number(startSec) || 0;
    var sp = Number(spanSec) || 0;
    if (sp <= 0) return cur >= st ? 1 : 0;
    return clamp01((cur - st) / sp);
  }

  function progressBetween(t, startSec, endSec, easing) {
    var st = Number(startSec) || 0;
    var en = Number(endSec);
    if (en !== en || en <= st) {
      var instant = (Number(t) || 0) >= st ? 1 : 0;
      return applyEasing(instant, easing);
    }
    var raw = clamp01(((Number(t) || 0) - st) / (en - st));
    return applyEasing(raw, easing || 'linear');
  }

  function revealAt(t, triggerSec, transitionSec, easing) {
    var span = transitionSec === undefined ? 0.24 : Math.max(0.001, Number(transitionSec));
    var raw = progress(t, triggerSec, span);
    return applyEasing(raw, easing === undefined ? 'easeOutCubic' : easing);
  }

  function stagger(index, total, p, overlap) {
    var n = Math.max(1, Number(total) || 1);
    var i = Math.max(0, Math.min(n - 1, Number(index) || 0));
    var ov = overlap === undefined ? 0.45 : clamp01(overlap);
    var span = 1 / Math.max(1, n - (n - 1) * ov);
    var start = i * span * (1 - ov);
    return clamp01((clamp01(p) - start) / span);
  }

  function formatTabularNumber(val, decimals, useGrouping, prefix, suffix) {
    var dec = Math.max(0, Math.min(6, Number(decimals) || 0));
    var num = Number(val);
    if (num !== num) num = 0;
    var sign = num < 0 ? '-' : '';
    var absFixed = Math.abs(num).toFixed(dec);
    var parts = absFixed.split('.');
    var intPart = parts[0];
    if (useGrouping) {
      var grouped = '';
      var count = 0;
      for (var idx = intPart.length - 1; idx >= 0; idx--) {
        if (count > 0 && count % 3 === 0) grouped = ',' + grouped;
        grouped = intPart.charAt(idx) + grouped;
        count++;
      }
      intPart = grouped;
    }
    var body = dec > 0 ? (intPart + '.' + parts[1]) : intPart;
    return String(prefix || '') + sign + body + String(suffix || '');
  }

  function countUp(t, fromOrOpts, toVal, startSec, endSec, extraOpts) {
    var fromNum = 0;
    var toNum = 100;
    var st = 0;
    var en = 1;
    var decimals = 0;
    var prefix = '';
    var suffix = '';
    var easing = 'easeOutExpo';
    var grouping = false;

    if (fromOrOpts && typeof fromOrOpts === 'object') {
      fromNum = fromOrOpts.from !== undefined ? Number(fromOrOpts.from) : 0;
      toNum = fromOrOpts.to !== undefined ? Number(fromOrOpts.to) : 0;
      st = fromOrOpts.start !== undefined ? Number(fromOrOpts.start) : 0;
      en = fromOrOpts.end !== undefined
        ? Number(fromOrOpts.end)
        : (st + (fromOrOpts.duration !== undefined ? Number(fromOrOpts.duration) : 0.8));
      decimals = fromOrOpts.decimals || 0;
      prefix = fromOrOpts.prefix || '';
      suffix = fromOrOpts.suffix || '';
      easing = fromOrOpts.easing || 'easeOutExpo';
      grouping = Boolean(fromOrOpts.grouping || fromOrOpts.useGrouping);
    } else {
      fromNum = Number(fromOrOpts) || 0;
      toNum = Number(toVal) || 0;
      st = startSec !== undefined ? Number(startSec) : 0;
      en = endSec !== undefined ? Number(endSec) : (st + 0.8);
      if (extraOpts && typeof extraOpts === 'object') {
        decimals = extraOpts.decimals || 0;
        prefix = extraOpts.prefix || '';
        suffix = extraOpts.suffix || '';
        easing = extraOpts.easing || 'easeOutExpo';
        grouping = Boolean(extraOpts.grouping || extraOpts.useGrouping);
      } else if (typeof extraOpts === 'number') {
        decimals = extraOpts;
      }
    }

    var p = progressBetween(t, st, en, easing);
    var cur = lerp(fromNum, toNum, p);
    return formatTabularNumber(cur, decimals, grouping, prefix, suffix);
  }

  function drawPath(el, p, easing) {
    if (!el) return;
    var eased = applyEasing(p, easing === undefined ? 'easeOutExpo' : easing);
    el.setAttribute('stroke-dashoffset', (100 * (1 - eased)).toFixed(2));
  }

  function setWordBeats(beats) {
    _wordBeats = Array.isArray(beats) ? beats.slice() : [];
  }

  function wordStart(token, fallbackSec) {
    var fb = fallbackSec === undefined ? 0 : Number(fallbackSec);
    var q = String(token == null ? '' : token).trim().toLowerCase();
    if (!q || !_wordBeats.length) return fb;
    for (var i = 0; i < _wordBeats.length; i++) {
      var item = _wordBeats[i];
      if (!item) continue;
      var w = String(item.word || '').trim().toLowerCase();
      if (w === q || (w && (w.indexOf(q) >= 0 || q.indexOf(w) >= 0))) {
        return Number(item.start) || fb;
      }
    }
    return fb;
  }

  function setDuration(sec) {
    var d = Number(sec);
    _duration = (d === d && d > 0.05) ? d : 5.0;
  }

  function getDuration() {
    return _duration;
  }

  function onSeek(fn) {
    if (typeof fn === 'function') {
      _listeners.push(fn);
    }
  }

  function registerSeek(fn) {
    _listeners = typeof fn === 'function' ? [fn] : [];
  }

  function clearSeekListeners() {
    _listeners = [];
  }

  function seekTo(t) {
    var sec = Number(t);
    if (sec !== sec || sec < 0) sec = 0;
    _currentTime = sec;
    for (var i = 0; i < _listeners.length; i++) {
      _listeners[i](_currentTime, _duration);
    }
    return {
      t: _currentTime,
      duration: _duration,
      progress: _duration > 0 ? clamp01(_currentTime / _duration) : 1,
    };
  }

  var api = {
    setDuration: setDuration,
    getDuration: getDuration,
    setWordBeats: setWordBeats,
    wordStart: wordStart,
    onSeek: onSeek,
    registerSeek: registerSeek,
    clearSeekListeners: clearSeekListeners,
    seek: seekTo,
    clamp01: clamp01,
    lerp: lerp,
    progress: progress,
    progressBetween: progressBetween,
    revealAt: revealAt,
    stagger: stagger,
    countUp: countUp,
    formatTabularNumber: formatTabularNumber,
    easeOutCubic: easeOutCubic,
    easeInOutCubic: easeInOutCubic,
    easeOutQuart: easeOutQuart,
    easeOutExpo: easeOutExpo,
    spring: spring,
    drawPath: drawPath,
  };

  global.ACBeat = api;
  if (!global.ACV6) {
    global.ACV6 = api;
  }
  global.__AC_SEEK__ = seekTo;
})(typeof window !== 'undefined' ? window : globalThis);
