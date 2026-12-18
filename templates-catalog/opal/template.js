(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var body = "'Poppins-Bold', " + T.sans;
  var ink = '#202034';
  var foil = '<defs><linearGradient id="pearl" x1="0" y1=".18" x2=".95" y2=".55">' +
    '<stop stop-color="#D0CBFF"/><stop offset=".3" stop-color="#E5FBFF"/>' +
    '<stop offset=".54" stop-color="#FFF6F0"/><stop offset=".73" stop-color="#EEE6FF"/>' +
    '<stop offset="1" stop-color="#B4B6F6"/></linearGradient>' +
    '<linearGradient id="chrome" x2=".95" y2=".12">' +
    '<stop stop-color="#5E5C95"/><stop offset=".18" stop-color="white"/><stop offset=".38" stop-color="#BC97CB"/>' +
    '<stop offset=".48" stop-color="white"/><stop offset=".68" stop-color="#8175B8"/>' +
    '<stop offset=".84" stop-color="#BDF7FF"/><stop offset="1" stop-color="#9683BD"/></linearGradient>' +
    '<linearGradient id="ground" x2="0" y2="1"><stop stop-color="#090820" stop-opacity="0"/>' +
    '<stop offset=".69" stop-color="#100D28" stop-opacity=".96"/><stop offset="1" stop-color="#191532"/></linearGradient></defs>';
  function draw(f) {
    var p = K.easeOutCubic(f.t/.75), a = f.t*1.7;
    var svg = foil + '<rect y="1500" width="1080" height="420" fill="#17132E"/><rect y="1080" width="1080" height="622" fill="url(#ground)"/>';
    if (f.title.length || f.kicker) {
      svg += '<g transform="translate(0 ' + (-78*(1-p)) + ')">' +
        '<path fill="url(#chrome)" d="M0 0H1080V311Q562 658 0 416Z"/>' +
        '<path fill="url(#pearl)" d="M0 0H1080V274Q562 634 0 410Z"/>' +
        '<g transform="translate(538 266) rotate(-10)">' +
        '<ellipse rx="490" ry="152" fill="none" stroke="url(#chrome)" stroke-width="3"/>' +
        '<path transform="translate(' + (490*Math.cos(a)) + ' ' + (152*Math.sin(a)) + ')" fill="white" ' +
        'd="M0 -57Q4 -5 46 0Q4 3 0 57Q-4 4 -46 0Q-4 -4 0 -57Z"/></g>' +
        T.line(f.kicker.toUpperCase(), 536, 172, 34, '#625986', 608, body, 700, 'middle') +
        T.line(f.title.join(' '), 536, 343, 171, ink, 773, italic, 400, 'middle') + '</g>';
    }
    if (f.main) {
      var q = K.easeOutCubic(f.age/.5);
      var main = caption(f.main, 'primary', 529, 1478, 840, 66, 78, 'white', body, 700, 'middle');
      svg += '<path transform="translate(530 1368) scale(' + q + ' 1)" d="M-334 -2H334V3H-334Z" fill="url(#chrome)"/>' +
        '<g transform="translate(0 ' + (14*(1-q)) + ')">' + main.svg + '</g>' +
        caption(f.source, 'source', 529, main.next, 836, 45, 55, '#E6DAFF', T.sans, 500, 'middle').svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:20, y:50, w:1040, h:465}, {slot:'caption', x:90, y:1340, w:886, h:373}];
  };
})();
