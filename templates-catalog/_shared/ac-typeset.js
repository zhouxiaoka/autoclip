/* Offline SVG text layout for two-track portrait templates. */
(function (global) {
  'use strict';
  var K = global.ACSvgKit;
  var sdk = global.ACTemplate;
  var sans = "'Helvetica Neue', Arial, 'PingFang SC', 'Microsoft YaHei', sans-serif";

  // Prefer two similarly wide lines. Never break an English token, separate
  // a word from its punctuation, or drop a suffix to fit the box.
  function rows(value, width, size, font, weight) {
    var text = String(value || '').trim();
    if (!text) return [];
    function measure(s) { return K.measureW(s, size, weight || 700, font || sans); }
    if (measure(text) <= width) return [text];
    var chars = Array.from(text), best = [text], score = Infinity;
    for (var i = 1; i < chars.length; i++) {
      if (!/\s/.test(chars[i]) && !/[\u3000-\u9fff]/.test(chars[i - 1] + chars[i])) continue;
      var a = chars.slice(0, i).join('').trim();
      var b = chars.slice(i).join('').trim();
      if (!a || !b || /^[，。、：；？！…）》」,.!?:;]/.test(b) || /[（《「(]$/.test(a)) continue;
      var cost = Math.max(measure(a), measure(b));
      if (cost < score) { best = [a, b]; score = cost; }
    }
    return best;
  }

  function line(value, x, y, size, color, width, font, weight, anchor) {
    if (!value) return '';
    font = font || sans;
    weight = weight || 700;
    var fitted = Math.min(size, Math.floor(size * width / K.measureW(value, size, weight, font)));
    return '<text x="' + x + '" y="' + y + '" text-anchor="' + (anchor || 'start') +
      '" font-family="' + font + '" font-weight="' + weight + '" font-size="' + fitted +
      '" fill="' + color + '">' + K.esc(value) + '</text>';
  }

  // Both rows of a track use the same size. Baselines of the translation
  // follow the actual line count, independently of the entry animation.
  function block(value, track, x, y, width, size, gap, color, font, weight, anchor) {
    var lines = rows(value, width, size, font, weight);
    if (!lines.length) return {svg: '', next: y};
    var max = Math.max.apply(null, lines.map(function (s) {
      return K.measureW(s, size, weight || 700, font || sans);
    }));
    var fitted = Math.min(size, Math.floor(size * width / max));
    var body = lines.map(function (s, i) {
      return line(s, x, y + gap * i, fitted, color, width, font, weight, anchor);
    }).join('');
    return {svg: '<g data-track="' + track + '">' + body + '</g>', next: y + gap * lines.length};
  }

  function create(draw) {
    var state = {}, stage = document.getElementById('stage');
    function setData(fill) { state = fill || {}; }
    function renderFrame(time) {
      var t = Math.max(0, Number(time) || 0);
      var cue = sdk.momentAt(state, t);
      var svg = draw({
        t: t, duration: state.T, cue: cue, age: t - K.momentStart(cue),
        title: (state.title_lines || []).filter(Boolean), kicker: state.kicker || '',
        main: K.cueText(cue, state.audience_language), source: sdk.sourceText(state, cue)
      });
      K.renderSvg(stage, svg);
      return svg || 'IDLE';
    }
    return {setData: setData, renderFrame: renderFrame};
  }
  global.ACType = {rows: rows, line: line, block: block, create: create, sans: sans};
})(window);
