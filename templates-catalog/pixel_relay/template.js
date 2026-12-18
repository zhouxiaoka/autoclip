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
  var pixel = "'PressStart2P-Regular', " + T.sans;
  var display = "'BarlowCondensed-Black', " + T.sans;
  var amber = '#FFCE58', mint = '#7DF5C0', black = '#0D1721';
  function draw(f) {
    var pack = state.creator_pack || {}, ev = eventAt(pack, f.t);
    var split = splitView();
    var main = caption(f.main, 'primary', 163, 0, 784, 79, 82, '#FFFAE3', display, 900);
    var sub = caption(f.source, 'source', 163, main.next-10, 775, 44, 54, mint, T.sans, 600);
    var h = (f.source ? sub.next : main.next-19) + 47;
    var top = (split ? 730 : 1360) - 44 - (main.next-82)/2;
    var head = split ? top-80 : 139;
    var svg = '';
    var message = ev && ev.label ? ev.label : f.title.join(' ');
    if (message) {
      var x = split ? 72 : 100;
      svg += '<g transform="translate(' + x + ' ' + head + ')">' +
        '<path d="M0 80V16H16V0H464V16H480V80Z" fill="' + (ev ? mint : amber) + '"/>' +
        T.line(message.toUpperCase(), 241, 56, 36, black, 427, pixel, 400, 'middle') + '</g>';
    }
    if (!f.main) return svg;
    var p = K.easeOutCubic(f.age/.21);
    var lights = '';
    for (var j = 0; j < 10; j++) {
      var lit = ev ? j < Math.ceil(10*ev.amount) : j === Math.floor(f.t*6)%10;
      lights += '<rect x="' + (600+j*40) + '" y="-48" width="29" height="24" fill="' +
        (lit ? mint : '#665942') + '" stroke="' + black + '" stroke-width="4"/>';
    }
    return svg + '<g transform="translate(0 ' + top + ')">' +
      '<path d="M46 0H1034V14H1050V' + (h-16) + 'H1034V' + h + 'H46V' +
      (h-16) + 'H30V14H46Z" fill="' + black + '" stroke="' + amber + '" stroke-width="6"/>' +
      lights + '<path d="M0 0h17v14h17v14h17v17H34v14H17v14H0Z" transform="translate(' +
      (67+16*p) + ' 20)" fill="' + mint + '"/>' +
      '<g transform="translate(0 ' + (79+10*(1-p)) + ')">' + main.svg + sub.svg + '</g></g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot: 'hook', x: 72, y: splitView() ? 520 : 139, w: 500, h: 112},
      {slot: 'caption', x: 26, y: splitView() ? 620 : 1250, w: 1028, h: 346}];
  };
})();
