(function () {
  'use strict';
  var root = document.getElementById('stage');
  var K = window.ACSvgKit, C = window.ACCaption;
  var state = {};
  var marks = [];
  window.setData = function (fill) {
    state = fill || {};
    marks = C.markers(state);
  };

  window.renderFrame = function (t) {
    var cue = window.ACTemplate.momentAt(state, t);
    var raw = K.cueText(cue, state.audience_language);
    var source = window.ACTemplate.sourceText(state, cue);
    var item = C.current(marks, cue);
    var body = item && item.start === cue.t0 ? raw.slice(item.prefix.length) : raw;
    var titleLines = (state.title_lines || []).filter(Boolean);
    var svg = '<defs>'
      + '<linearGradient id="topSc" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0.62"/><stop offset="100%" stop-color="#000" stop-opacity="0"/></linearGradient>'
      + '<linearGradient id="botSc" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#000" stop-opacity="0"/><stop offset="100%" stop-color="#000" stop-opacity="0.68"/></linearGradient>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="5" stdDeviation="10" flood-color="#000" flood-opacity="0.72"/></filter>'
      + '</defs>';

    svg += '<rect x="0" y="0" width="1080" height="380" fill="url(#topSc)"/>'
      + '<rect x="0" y="1180" width="1080" height="740" fill="url(#botSc)"/>';

    svg += '<g filter="url(#sh)">';
    titleLines.slice(0, 2).forEach(function (line, i) {
      svg += C.text(line, 540, 195 + i * 58, i ? 38 : 58, '#FFFFFF', 880);
    });

    // Pin the number to the start of the item, not to each new sentence.
    if (item) {
      var scale = 0.78 + 0.22 * K.spring(t - item.start, 0.24);
      svg += '<g transform="translate(152,1368) scale(' + scale + ')">' +
        C.text('#' + Number(item.number), 0, 0, 112, '#DC2626', 158, K.POSTER, 400) + '</g>';
    }
    var left = item ? 258 : 106;
    var width = item ? 690 : 842;
    var lines = [];
    if (body) {
      var up = body.toUpperCase();
      var progress = K.easeOutQuint((t - K.momentStart(cue)) / 0.24);
      lines = /\s/.test(up) ? K.wrapLines(up, width, 44, 700, K.SANS, 2) : C.rows(up, 44, width);
      var y = lines.length === 1 ? 1352 : 1322;
      svg += '<g transform="translate(' + ((1 - progress) * 24) + ',0)" opacity="' + progress + '">';
      lines.forEach(function (line, i) {
        svg += C.text(line, left, y + i * 56, 44, '#FFFFFF', width, K.SANS, 700, 'start');
      });
      svg += '</g>';
    }
    // Align both languages to the same edge, clear of the number column.
    if (source) {
      C.rows(source, 38, width).forEach(function (line, i) {
        svg += C.text(line, left, (lines.length === 2 ? 1440 : 1414) + i * 48,
          38, '#F1F2F5', width, K.SANS, 500, 'start');
      });
    }
    svg += '</g>';
    K.renderSvg(root, svg);
    return svg;
  };
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 90, y: 140, w: 900, h: 140},
      {slot: 'caption', x: 70, y: 1260, w: 910, h: 260}];
  };
})();
