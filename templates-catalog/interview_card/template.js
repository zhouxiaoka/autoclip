(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var body = "'Poppins-Bold', " + T.sans;
  var ivory = '#FFF4D9', blue = '#92C2FF';
  var portrait = '<defs><linearGradient id="ink" x2="0" y2="1">' +
    '<stop stop-color="#09122C" stop-opacity=".87"/><stop offset=".21" stop-color="#09122C" stop-opacity="0"/>' +
    '<stop offset=".49" stop-color="#061028" stop-opacity="0"/><stop offset=".69" stop-color="#061431" stop-opacity=".91"/>' +
    '<stop offset="1" stop-color="#052268"/></linearGradient></defs><rect width="1080" height="1920" fill="url(#ink)"/>';
  function draw(f) {
    var svg = portrait, labels = window.ACTemplate.labels(state);
    var guest = state.guest || {};
    var speaker = f.cue && f.cue.speaker;
    var name = speaker || (!(state.hosts || []).length && guest.name);
    var role = name && name === guest.name ? guest.role : '';
    var first = name && (state.moments || []).find(function (m) { return m.speaker === name; });
    var elapsed = first ? f.t-first.t0 : f.t;
    var byline = name && elapsed < 3.3;
    var p = K.easeOutQuint(f.t/.55);
    svg += '<path d="M85 144h' + 896*p + '" stroke="' + blue + '" stroke-width="4"/>' +
      T.line(f.kicker || state.issue, 86, 214, 40, blue, 325, body, 700) +
      T.line(f.title.join(' '), 979, 215, 59, ivory, 546, serif, 400, 'end');
    if (byline) {
      var u = K.easeOutQuint(elapsed/.53);
      svg += '<g opacity="' + K.clamp01((3.3-elapsed)/.28) + '" transform="translate(0 ' + 36*(1-u) + ')">' +
        T.line(name, 82, 1294, 156, ivory, 849, serif, 400) +
        T.line(role, 87, 1150, 40, blue, 798, body, 700) + '</g>';
    }
    if (f.main) {
      var who = window.ACTemplate.isHost(state, speaker) ? labels.host : '';
      var main = caption(who + f.main, 'primary', 90, 1417, 850, 64, 81, 'white', body, 700);
      svg += '<g transform="translate(0 ' + 14*(1-K.easeOutCubic(f.age/.34)) + ')">' + main.svg + '</g>' +
        caption(f.source, 'source', 92, main.next, 846, 46, 56, '#B9D7FF', T.sans, 600).svg;
    }
    var source = state.kicker && state.issue && state.issue !== guest.name + ' · Interview' ? state.issue : '';
    return svg + '<path d="M90 1700H938" stroke="' + blue + '" stroke-width="2"/>' +
      T.line(source, 90, 1752, 32, blue, 378, T.sans, 500) +
      T.line(state.translated ? labels.translated : labels.excerpt, 938, 1752, 32, blue, 444, T.sans, 500, 'end');
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:80, y:138, w:910, h:105}, {slot:'caption', x:72, y:1065, w:908, h:710}];
  };
})();
