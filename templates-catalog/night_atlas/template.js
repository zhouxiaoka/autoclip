(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var moon = '#F9F6FF', lilac = '#D0C5FF';
  var sky = '<defs><radialGradient id="sky" cy=".18" r=".82">' +
    '<stop stop-color="#422F72"/><stop offset=".63" stop-color="#100F2B"/><stop offset="1" stop-color="#030510"/>' +
    '</radialGradient></defs><rect width="1080" height="656" fill="url(#sky)"/>' +
    '<path fill="#040614" d="M0 1264H1080V1920H0Z"/>';
  var spark = '<path d="M0-32Q2-2 25 0Q2 2 0 32Q-2 2-25 0Q-2-2 0-32Z" fill="#FFF"/>';
  // Fixed points keep stars stationary during a seek or a caption change.
  for (var i = 1; i < 137; i++) {
    var x = i*397%1080, y = i*i*43%652;
    sky += '<circle cx="' + x + '" cy="' + y + '" r="' + (1+i%3) + '" fill="white" opacity=".45"/>';
  }
  var band = '<g transform="translate(540 314) rotate(-14)" stroke="#E9DCFF" fill="none">' +
    '<ellipse rx="464" ry="198" stroke-width="2"/>' +
    '<ellipse rx="493" ry="218" opacity=".55" stroke-dasharray="2 13" stroke-width="4"/></g>';

  function draw(f) {
    var phase = f.duration > 0 ? K.clamp01(f.t/f.duration) : 0;
    var angle = 2*Math.PI*phase-Math.PI/2;
    var svg = sky + band + '<g transform="translate(540 314) rotate(-14) translate(' +
      (464*Math.cos(angle)) + ' ' + (198*Math.sin(angle)) + ') rotate(14)">' +
      '<circle r="24" fill="#E5CEFF" opacity=".24"/>' + spark + '</g>' +
      T.line(f.title.join(' '), 540, 378, 203, moon, 717, serif, 400, 'middle') +
      T.line(f.kicker, 540, 623, 32, lilac, 666, T.sans, 500, 'middle');
    if (f.main) {
      var main = caption(f.main, 'primary', 531, 1410, 840, 65, 83, moon, T.sans, 500, 'middle');
      var sub = caption(f.source, 'source', 531, main.next, 835, 45, 55, lilac, T.sans, 500, 'middle');
      var p = K.easeOutQuint(f.age/.45);
      svg += '<g transform="translate(0 ' + (13*(1-p)) + ')">' + main.svg + sub.svg + '</g>' +
        '<g transform="translate(540 1760)"><path stroke="#AA91CD" stroke-width="2" d="M-210 0H-42M42 0H210"/>' +
        '<g transform="rotate(' + (90*p) + ')">' + spark + '</g></g>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:27, y:52, w:1026, h:597}, {slot:'caption', x:94, y:1320, w:876, h:352}];
  };
})();
