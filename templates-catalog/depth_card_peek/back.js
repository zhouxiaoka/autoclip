(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var state = {};
  var display = "'Anton-Regular', " + T.sans;
  // Engraved loops on the far end of the ticket pass behind the subject.
  var loops = '';
  for (var i = 0; i < 32; i++) {
    loops += '<ellipse rx="174" ry="74" transform="rotate(' + (i*5.625) + ')"/>';
  }
  function draw(f) {
    var vars = state.vars || {};
    var title = f.title.join(' ');
    if (vars.depth_enabled === false || !/\d/.test(title) || f.t >= 7.6) return '';
    var accent = /^#[a-f\d]{6}$/i.test(vars.accent_color) ? vars.accent_color : '#95F0C9';
    var number = title.match(/^([+\-−]?\d[\d,.]*%?)\s+(.+)$/);
    var first = number ? number[1] : f.title[0];
    var second = number ? number[2] : f.title.slice(1).join(' ');
    var u = K.easeOutQuint(f.t/.58), fade = K.clamp01((7.6-f.t)/.8);
    return '<g transform="translate(49 ' + (142+76*(1-u)) + ') scale(.88) rotate(-5 340 220)" opacity="' + u*fade + '">' +
      '<rect x="3" y="14" width="721" height="466" rx="28" fill="#0A211E"/>' +
      '<rect width="721" height="466" rx="28" fill="' + accent + '"/>' +
      '<g stroke="#0C332A" fill="none"><rect x="15" y="15" width="691" height="436" rx="18" stroke-width="3"/>' +
      '<g transform="translate(521 230) rotate(' + f.t*7 + ')" stroke-width="2" opacity=".55">' + loops + '</g>' +
      '<path d="M332 18V448" stroke-dasharray="10 9" stroke-width="3"/></g>' +
      T.line(first, 48, second ? 304 : 354, 312, '#0A2824', 263, display, 400) +
      T.line(second.toUpperCase(), 49, 401, 71, '#0A2824', 260, display, 400) + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = function (fill) {
    state = fill || {};
    renderer.setData(state);
  };
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:25, y:106, w:692, h:560}];
  };
})();
