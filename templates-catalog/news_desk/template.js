(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var face = "'BarlowCondensed-Black', " + T.sans;
  var blue = '#003D9B', red = '#D71F3B', white = '#FFFFFF';
  var base = '<defs><linearGradient id="desk" x2="1" y2=".25">' +
    '<stop stop-color="#03255C"/><stop offset=".6" stop-color="#06469C"/>' +
    '<stop offset="1" stop-color="#001D4D"/></linearGradient></defs>';

  function globe(time) {
    var svg = '<g transform="translate(156 199) rotate(-20)" fill="none" stroke="white" stroke-width="3.5">' +
      '<circle r="46"/><path d="M-46 0H46M-39 -23H39M-39 23H39"/>';
    for (var i = 0; i < 3; i++) {
      var rx = Math.abs(Math.sin(time*.55 + i*Math.PI/3))*46;
      svg += '<ellipse rx="' + rx + '" ry="46"/>';
    }
    return svg + '</g>';
  }

  function draw(f) {
    var svg = base;
    if (f.kicker) {
      var w = Math.min(606, K.measureW(f.kicker.toUpperCase(), 48, 900, face)+65);
      svg += '<rect x="91" y="134" width="130" height="130" fill="' + blue + '"/>' +
        '<rect x="221" y="151" width="' + w + '" height="96" fill="' + red + '"/>' +
        globe(f.t) + T.line(f.kicker.toUpperCase(), 252, 216, 48, white, w-60, face, 900);
    }
    var speaker = f.cue && f.cue.speaker;
    var start = 1-K.easeOutQuint(f.t/.46);
    if (speaker) {
      var name = speaker.toUpperCase();
      var width = Math.min(833, K.measureW(name, 46, 700, T.sans)+96);
      svg += '<path d="M59 1142h' + width + 'l-20 78H59Z" fill="' + red + '"/>' +
        T.line(name, 99, 1198, 46, white, width-90, T.sans, 700);
    }
    if (f.title.length) {
      svg += '<g transform="translate(' + (-36*start) + ' 0)">' +
        '<path fill="#F7FAFF" d="M59 1220H1021V1326H59Z"/>' +
        '<path fill="' + blue + '" d="M59 1220H78V1326H59Z"/>' +
        T.line(f.title.join(' ').toUpperCase(), 99, 1302, 92, '#041A40', 857, face, 900) + '</g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 100, 1419, 851, 60, 77, white, T.sans, 700);
      var sub = caption(f.source, 'source', 101, main.next, 845, 44, 55, '#C8EAFF', T.sans, 500);
      var end = sub.next-4;
      svg += '<rect x="59" y="1326" width="962" height="' + (end-1326) + '" fill="url(#desk)"/>' +
        main.svg + sub.svg + '<rect x="59" y="' + end + '" height="8" width="' +
        (962*K.easeOutQuint(f.age/.35)) + '" fill="' + red + '"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:50, y:1140, w:975, h:186}, {slot:'caption', x:58, y:1326, w:966, h:365}];
  };
})();
