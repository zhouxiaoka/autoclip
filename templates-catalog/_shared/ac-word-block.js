/* Two-row Chinese captions. Keep a whole clause when it fits, then prefer word boundaries. */
(function (global) {
  'use strict';
  var T = global.ACType, K = global.ACSvgKit;
  var words = typeof Intl !== 'undefined' && Intl.Segmenter
    ? new Intl.Segmenter('zh', {granularity: 'word'}) : null;

  global.ACWordBlock = function (value, track, x, y, width, size, gap, color, font, weight, anchor) {
    var text = String(value || '').trim();
    function measure(s) { return K.measureW(s, size, weight, font); }
    if (!/[\u3400-\u9fff]/.test(text) || measure(text) <= width) {
      return T.block.apply(null, arguments);
    }

    var best, score = Infinity;
    function consider(i) {
      var a = text.slice(0, i).trim(), b = text.slice(i).trim();
      if (!a || !b || /^[，。、：；？！…）》」』,.!?:;]/.test(b) || /[（《「『(]$/.test(a)) return;
      var left = measure(a), right = measure(b), longer = Math.max(left, right);
      var shorter = Math.min(left, right);
      // Avoid shrinking the font just to break at a comma, or leaving an orphan.
      var clause = /[，。？！；：,.!?;:]$/.test(a) && shorter >= longer*.29;
      var cost = Math.max(0, longer-width)*4 + longer - (clause ? width*.31 : 0);
      if (cost < score) {
        best = [a, b];
        score = cost;
      }
    }
    if (words) {
      for (var part of words.segment(text)) consider(part.index);
    } else {
      for (var i = 1; i < text.length; i++) {
        if (/[，。？！；：]/.test(text[i-1])) consider(i);
      }
    }
    if (!best) return T.block.apply(null, arguments);
    var max = Math.max(measure(best[0]), measure(best[1]));
    var fit = Math.min(size, Math.floor(size*width/max));
    var svg = best.map(function (row, index) {
      return T.line(row, x, y+index*gap, fit, color, width, font, weight, anchor);
    }).join('');
    return {svg: '<g data-track="' + track + '">' + svg + '</g>', next: y+2*gap};
  };
})(window);
