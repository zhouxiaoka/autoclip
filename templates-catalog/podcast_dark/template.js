(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var body = "'Poppins-Bold', " + T.sans, poster = "'Anton-Regular', " + T.sans;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var cream = '#FFF0CD', gold = '#FFB951';
  var panel = '<defs><radialGradient id="dial" cx=".5" cy="0" r=".88">' +
    '<stop stop-color="#673217"/><stop offset=".8" stop-color="#251511"/><stop offset="1" stop-color="#160E0E"/>' +
    '</radialGradient><pattern id="mesh" width="17" height="17" patternUnits="userSpaceOnUse">' +
    '<circle cx="8" cy="8" r="3" fill="#FCBB68" opacity=".16"/></pattern></defs>' +
    '<rect width="1080" height="656" fill="url(#dial)"/><rect width="1080" height="656" fill="url(#mesh)"/>' +
    '<rect y="1264" width="1080" height="656" fill="#1B1110"/>' +
    '<path stroke="#B7794A" stroke-width="6" d="M0 653H1080M0 1267H1080"/>' +
    '<path fill="#160F0C" stroke="#B7794A" stroke-width="3" d="M84 546Q540 406 996 546V618Q540 488 84 618Z"/>';
  for (var i=0; i<=80; i++) {
    var t = i/80, y = 543-256*t*(1-t);
    panel += '<path stroke="' + (i%5 ? '#AF8059' : cream) + '" stroke-width="' + (i%5 ? 3 : 5) +
      '" d="M' + (103+874*t) + ' ' + y + 'v' + (i%5 ? 23 : 46) + '"/>';
  }
  function draw(f) {
    var labels = window.ACTemplate.labels(state), guest = state.guest || {};
    var t = f.duration ? K.clamp01(f.t/f.duration) : 0;
    var u = K.easeOutCubic(f.t/.6), speaker = f.cue && f.cue.speaker;
    var svg = panel + T.line(f.kicker || state.issue, 540, 171, 45, gold, 628, body, 700, 'middle') +
      '<g transform="translate(0 ' + (29*(1-u)) + ')">' +
      T.line(f.title.join(' ').toUpperCase(), 540, 395, 198, cream, 907, poster, 400, 'middle') + '</g>' +
      '<g transform="translate(' + (103+874*t) + ' ' + (538-256*t*(1-t)) + ')">' +
      '<path d="M0 -11V71" stroke="#FF5427" stroke-width="10"/><circle cy="71" r="10" fill="#FF5427"/></g>';
    if (f.main) {
      var main = caption(f.main, 'primary', 176, 1430, 768, 97, 99, cream, italic, 400);
      var q = K.easeOutQuint(f.age/.5);
      svg += '<g transform="translate(0 ' + (16*(1-q)) + ')">' +
        T.line('“', 66, 1506, 238, gold, 103, italic, 400) + main.svg + '</g>' +
        caption(f.source, 'source', 178, main.next-8, 767, 44, 55, '#FFD399', T.sans, 600).svg;
    }
    var byline = speaker || (!(state.hosts || []).length && guest.name);
    svg += T.line(byline, 175, 1764, 42, gold, 365, body, 700) +
      T.line(state.translated ? labels.translated : labels.excerpt, 941, 1764, 30, '#DCB499', 389, T.sans, 500, 'end');
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:65, y:106, w:949, h:531}, {slot:'caption', x:59, y:1282, w:913, h:515}];
  };
})();
