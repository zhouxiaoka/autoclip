(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var blue = '#AEF8F1';
  var mist = '<defs><linearGradient id="mist" x2="0" y2="1">' +
    '<stop stop-color="#021728" stop-opacity=".88"/><stop offset=".34" stop-color="#002338" stop-opacity="0"/>' +
    '<stop offset=".5" stop-opacity="0"/><stop offset=".73" stop-color="#031C2A" stop-opacity=".83"/>' +
    '<stop offset="1" stop-color="#021728"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#mist)"/>';

  function draw(f) {
    var svg = mist;
    if (f.title.length && f.t < 5) {
      svg += '<g opacity="' + K.clamp01((5 - f.t) / .8) + '">';
      // Staggered ripples return to zero opacity at both ends of each cycle.
      for (var i = 0; i < 6; i++) {
        var phase = (f.t / 4 + i/6) % 1;
        var opacity = Math.sin(phase * Math.PI) * .56;
        svg += '<ellipse cx="540" cy="197" rx="' + (32 + 260*phase) + '" ry="' + (6 + 55*phase) +
          '" fill="none" stroke="' + blue + '" stroke-width="2.5" opacity="' + opacity + '"/>';
      }
      svg += '<circle cx="540" cy="193" r="9" fill="' + blue + '"/>' +
        T.line(f.title.join(' '), 540, 424, 153, '#F2FFFF', 867, serif, 400, 'middle') + '</g>';
    }
    if (f.main) {
      var main = T.block(f.main, 'primary', 532, 1392, 838, 80, 94, '#FFFFFF', serif, 400, 'middle');
      var p = K.easeOutCubic(f.age / .34);
      svg += '<g opacity="' + (.65 + .35*p) + '" transform="translate(0 ' + 12*(1-p) + ')">' +
        main.svg + '</g>' + T.block(f.source, 'source', 532, main.next, 823, 45, 55, blue, T.sans, 500, 'middle').svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:82, y:126, w:915, h:351}, {slot:'caption', x:94, y:1284, w:872, h:407}];
  };
})();
