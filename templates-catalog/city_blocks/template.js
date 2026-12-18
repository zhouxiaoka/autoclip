(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var face = "'Poppins-ExtraBold', " + T.sans;
  var black = '#12172B', paper = '#FFF4DC', red = '#FF4A2E', blue = '#243DD5';
  var base = '<defs><linearGradient id="street" x2="0" y2="1">' +
    '<stop stop-color="#101226" stop-opacity=".42"/><stop offset=".45" stop-opacity="0"/>' +
    '<stop offset=".58" stop-opacity="0"/><stop offset=".73" stop-color="#080C22" stop-opacity=".87"/>' +
    '<stop offset="1" stop-color="#080C22"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#street)"/>';
  function draw(f) {
    var p = K.easeOutQuint(f.t/.62);
    var svg = base + '<g transform="translate(0 ' + (-64*(1-p)) + ')">' +
      '<path fill="' + paper + '" d="M376 124H1080V348H376Z"/>' +
      '<path fill="' + blue + '" d="M376 348H1080V549H376Z"/>' +
      '<circle cx="923" cy="236" r="81" fill="' + red + '"/>' +
      '<path fill="#FFCA33" d="M923 348h157v201H923Z"/>' +
      '<path fill="' + black + '" d="M923 549l157-201v201Z"/></g>';
    var title = f.title.length > 1 ? [f.title[0], f.title.slice(1).join(' ')] :
      T.rows(f.title[0], 453, 154, face, 800);
    svg += T.line(title[0], 399, 285-58*(1-p), 154, black, 418, face, 800) +
      T.line(title[1] || f.kicker, 405, 498-58*(1-p), 153, paper, 480, face, 800);
    if (!title[1] && !f.kicker) {
      svg += '<path transform="translate(0 ' + (-64*(1-p)) + ')" fill="' + paper +
        '" d="M408 549v-66h52v66h14V394h54v155h14V445h92v104h15V422h39v127h13V378h68v171h14V464h106v85Z"/>';
    }
    if (title[1]) svg += T.line(f.kicker, 404, 610, 39, paper, 536, face, 800);
    if (f.main) {
      var enter = K.easeOutCubic(f.age/.28);
      var main = T.block(f.main, 'primary', 103, 1410, 829, 63, 78, paper, face, 800);
      svg += '<g transform="translate(105 1270) scale(' + (.4+.6*enter) + ' 1)">' +
        '<rect width="76" height="28" fill="' + red + '"/><rect x="76" width="76" height="28" fill="#FFCA33"/>' +
        '<rect x="152" width="76" height="28" fill="#455BFF"/></g>' + main.svg +
        T.block(f.source, 'source', 105, main.next, 822, 44, 55, '#FFDA63', T.sans, 600).svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:370, y:60, w:710, h:570}, {slot:'caption', x:96, y:1260, w:860, h:409}];
  };
})();
