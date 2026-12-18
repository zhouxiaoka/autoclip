(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var state = {};
  // Event timing is supplied in output frames. Recompute it on every seek.
  function eventAt(pack, t) {
    // Creator Pack event frames always use its 30 fps clock.
    var frame = Math.floor(t * 30 + .0001);
    var list = pack.events || [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i], age = frame - e.frame;
      var left = e.enter + e.hold + e.exit - age;
      if (age >= 0 && left > 0) {
        return {label: String(e.label || '').trim(), amount: Math.min(1,
          (age+1)/Math.max(1,e.enter), left/Math.max(1,e.exit))};
      }
    }
    return null;
  }
  function splitView() {
    var pack = state.creator_pack || {};
    return pack.camera_active && pack.slots && pack.slots.camera && pack.layout_id === 'viral_split';
  }
  var face = "'PackSlant', " + T.sans;
  var red = '#FE4538';
  function draw(f) {
    var pack = state.creator_pack || {}, event = eventAt(pack, f.t);
    var split = splitView();
    var y = split ? 765 : 1380;
    var svg = '';
    if (pack.host) {
      svg += '<path d="M68 124h18v56H68Z" fill="' + red + '"/>' +
        T.line(String(pack.host), 108, 170, 43, '#FFF', 542, T.sans, 800);
    }
    if (!f.main && !event) return svg;
    var p = K.easeOutQuint(f.age/.29);
    var a = caption(f.main, 'primary', 540, 0, 850, 91, 96, '#FFF7E9', face, 900, 'middle');
    var b = caption(f.source, 'source', 540, a.next-14, 836, 46, 55, '#FFE3D2', T.sans, 600, 'middle');
    var h = (f.source ? b.next : a.next-31) + 51;
    var top = y-h/2;
    if (f.main) {
      svg += '<g transform="translate(0 ' + top + ')">' +
        '<path d="M0 0H1080V' + h + 'H0Z" fill="#131116" fill-opacity=".94"/>' +
        '<path d="M0 0H1080M0 ' + h + 'H1080" fill="none" stroke="' + red + '" stroke-width="5"/>' +
        '<path d="M0 5h86L0 ' + (h-5) + 'ZM1080 5v' + (h-10) + 'h-86Z" fill="' + red + '"/>' +
        '<g transform="translate(' + (-42*(1-p)) + ' 84)" font-style="italic">' + a.svg + '</g>' +
        '<g transform="translate(0 84)">' + b.svg + '</g></g>';
    }
    if (event) {
      var q = pack.reduced_motion ? 1 : K.easeOutCubic(event.amount);
      var line = f.main ? top + h : y;
      svg += '<g transform="translate(' + (-540*(1-q)) + ' ' + line + ') skewX(-14)" opacity="' + q + '">' +
        '<path d="M-50 0H494V126H-50Z M508 0H540V126H508Z M556 0H568V126H556Z" fill="' + red + '"/>' +
        T.line(event.label || 'WASTED', 94, 99, 102, '#121016', 364, "'PackBlack', " + T.sans, 900) + '</g>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'caption', x: 0, y: splitView() ? 540 : 1190, w: 1080, h: 505}];
  };
})();
