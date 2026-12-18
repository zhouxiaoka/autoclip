(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  var amber = '#FFBA37', face = "'PackSlant', " + T.sans;
  function draw(f) {
    var pack = state.creator_pack || {}, cam = pack.slots && pack.slots.camera;
    var svg = S.shade(950, 1510, '#140E0C', .75);
    if (pack.camera_active && pack.layout_id === 'viral_pip' && Array.isArray(cam) && cam.length === 4) {
      var w = cam[2], h = cam[3];
      svg += '<g transform="translate(' + cam[0] + ' ' + cam[1] + ')">' +
        '<rect width="' + w + '" height="' + h + '" fill="none" stroke="#16120E" stroke-width="9"/>' +
        '<path d="M-4 86V-4H86M' + (w+4) + ' ' + (h-86) + 'v90h-90" stroke="' + amber +
        '" stroke-width="13" fill="none"/></g>';
    }
    var title = f.title.join(' ');
    if (title && f.t < 3) {
      svg += '<g transform="translate(82 238) rotate(-5)" opacity="' + K.clamp01((3-f.t)/.4) + '">' +
        '<path d="M-5 17h326l-6 12H-11Zm341 0h22l-6 12h-22Z" fill="' + amber + '"/>' +
        '<g font-style="italic" stroke="#231915" stroke-width="9" paint-order="stroke">' +
        T.line(title.toUpperCase(), 0, 0, 88, '#FFF', 504, face, 900) + '</g></g>';
    }
    svg += S.gaming(pack, f.t, amber);
    if (!f.main) return svg;
    var p = pack.reduced_motion ? 1 : K.easeOutQuint(f.age/.32);
    var a = caption(f.main, 'primary', 110, 1350, 834, 99, 108, amber, face, 900);
    var b = caption(f.source, 'source', 116, a.next-20, 822, 46, 56, '#FFF', T.sans, 700);
    return svg + '<g transform="translate(' + (-76*(1-p)) + ' 0)" font-style="italic" ' +
      'stroke="#170F09" stroke-linejoin="round" paint-order="stroke" stroke-width="14">' + a.svg +
      '</g><g stroke="#170F09" paint-order="stroke" stroke-width="6">' + b.svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:80,y:1190,w:920,h:440}, {slot:'hook',x:64,y:140,w:544,h:144}];
  };
})();
