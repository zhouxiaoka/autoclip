(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  var S = window.ACStage;
  var lilac = '#C8ABFF', face = "'PackBlack', " + T.sans;
  function seam() {
    var p = state.creator_pack || {}, cam = p.slots && p.slots.camera;
    if (!p.camera_active || p.layout_id !== 'viral_split' || !cam) return 1360;
    return Array.isArray(cam) && cam.length === 4 ? cam[1]+cam[3] : 730;
  }
  function draw(f) {
    var pack = state.creator_pack || {}, y = seam(), title = f.title.join(' ');
    var p = pack.reduced_motion ? 1 : K.easeOutCubic(f.age/.32);
    var svg = S.gaming(pack, f.t, lilac);
    if (!f.main && !title) return svg;
    var a = caption(f.main, 'primary', 540, 0, 852, 90, 98, '#FFF', face, 900, 'middle');
    var b = caption(f.source, 'source', 540, a.next-18, 830, 45, 54, '#E1D9FF', T.sans, 600, 'middle');
    var height = f.main ? (f.source ? b.next+79 : a.next+36) : 0;
    svg += '<g transform="translate(0 ' + (y-height*.5) + ')">';
    if (title) {
      svg += '<path d="M278 0l44-62h436l44 62Z" fill="' + lilac + '"/>' +
        T.line(title.toUpperCase(), 540, -14, 45, '#201A35', 422, face, 900, 'middle');
    }
    if (f.main) {
      svg += '<rect width="1080" height="' + height + '" fill="#18102C" fill-opacity=".96"/>' +
        '<path d="M0 0H1080M0 ' + height + 'H1080" stroke="' + lilac + '" stroke-width="5"/>' +
        '<g transform="translate(0 ' + (87+16*(1-p)) + ')">' + a.svg+b.svg + '</g>';
      [-1,1].forEach(function (d) {
        svg += '<path d="M0 -32l24 32-24 32M-22 -32l24 32-24 32" fill="none" stroke="' +
          lilac + '" stroke-width="9" transform="translate(' + (540 + d*(498-10*p)) + ' ' +
          height/2 + ') scale(' + (-d) + ' 1)"/>';
      });
    }
    return svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'caption',x:0,y:seam()-244,w:1080,h:440}];
  };
})();
