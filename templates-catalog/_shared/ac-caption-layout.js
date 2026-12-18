/* Layout primitives for the catalog. All coordinates use the 1080 x 1920 canvas. */
(function (global) {
  'use strict';
  var K = global.ACSvgKit;
  var sdk = global.ACTemplate;
  function text(value, x, y, size, color, width, font, weight, align) {
    if (!value) return '';
    font = font || K.SANS;
    weight = weight || 700;
    var fitted = Math.min(size, Math.floor(width * size / K.measureW(value, size, weight, font)));
    return '<text text-anchor="' + (align || 'middle') + '" x="' + x + '" y="' + y +
      '" font-family="' + font + '" font-weight="' + weight + '" font-size="' + fitted +
      '" fill="' + K.esc(color) + '">' + K.esc(value) + '</text>';
  }

  function rows(raw, size, width, font) {
    if (K.measureW(raw, size, 700, font) <= width) return [raw];
    var chars = Array.from(raw);
    var mid = Math.ceil(chars.length / 2);
    var best = mid, distance = Infinity;
    for (var i = 1; i < chars.length; i++) {
      if (/\s|[\u3040-\u9fff]/.test(chars[i]) && Math.abs(i - mid) < distance) {
        best = i;
        distance = Math.abs(i - mid);
      }
    }
    return [chars.slice(0, best).join('').trim(), chars.slice(best).join('').trim()];
  }

  // Only trust explicit list syntax. In particular, decimals, dates and times
  // must not turn into item numbers. Rebuild on setData so seeks are stateless.
  function markers(data) {
    var marks = [];
    sdk.moments(data).forEach(function (cue) {
      var raw = K.cueText(cue, data.audience_language);
      var match = raw.match(/^(?:(?:step|chapter|part)\s+(\d{1,2})(?=$|[\s:.)-])|第\s*(\d{1,2}|[一二三四五六七八九十])\s*[步章节条点项]|#(\d{1,2})(?=$|[\s:.)-])|(\d{1,2})(?:\.\s+|[)、]))[\s:：.、)-]*/i);
      if (!match) return;
      var token = match[1] || match[2] || match[3] || match[4];
      var n = Number(token) || '一二三四五六七八九十'.indexOf(token) + 1;
      if (n > 0) marks.push({start: cue.t0, number: String(n).padStart(2, '0'), prefix: match[0]});
    });
    return marks.sort(function (a, b) { return a.start - b.start; });
  }

  function current(marks, cue) {
    if (!cue) return null;
    for (var i = marks.length - 1; i >= 0; i--) {
      if (marks[i].start <= cue.t0) return marks[i];
    }
    return null;
  }

  function metric(data, t, depth, accent) {
    var lines = (data.title_lines || []).map(function (s) { return s.trim(); }).filter(Boolean);
    if (!lines.length || !/\d/.test(lines.join(' '))) return '';
    var progress = K.easeOutQuint((t - 0.05) / 0.42);
    var y = (depth ? 338 : 260) + (1 - progress) * (depth ? 96 : -24);
    var detail = lines.slice(1).join(' ') || data.kicker;
    return '<g transform="translate(540 ' + y + ')" opacity="' + progress + '">' +
      '<rect x="-416" y="-102" width="832" height="204" rx="30" fill="#0A141E" fill-opacity=".94"/>' +
      '<rect x="-382" y="-59" width="9" height="118" rx="4" fill="' + K.esc(accent) + '"/>' +
      text(lines[0], -340, detail ? 0 : 26, 78, '#ffffff', 710, K.SANS, 700, 'start') +
      text(detail, -338, 57, 35, '#C3D5E2', 710, K.SANS, 500, 'start') + '</g>';
  }

  function caption(raw, age, size, x, width, fill) {
    if (!raw) return '';
    var p = K.easeOutQuint(age / 0.22);
    var lines = rows(raw, size, width);
    var y = 1420 - (lines.length - 1) * 36 + 20 * (1 - p);
    return '<g opacity="' + p + '" stroke="#0B1018" stroke-opacity=".86" stroke-width="9" paint-order="stroke" stroke-linejoin="round">' +
      lines.map(function (line, i) {
        return text(line, x, y + i * 76, size, fill || '#FFFFFF', width);
      }).join('') + '</g>';
  }

  global.ACCaption = {text: text, rows: rows, markers: markers, current: current, metric: metric, caption: caption};
})(window);
