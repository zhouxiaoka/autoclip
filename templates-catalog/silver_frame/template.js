(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var italic = "'InstrumentSerif-Italic', 'Songti SC', 'SimSun', serif";
  var condensed = "'BarlowCondensed-Black', " + T.sans;
  var amber = '#FFCC56';
  function draw(f) {
    var svg = '<defs><linearGradient id="wash" x2="0" y2="1">' +
      '<stop stop-color="#000" stop-opacity=".63"/><stop offset=".32" stop-opacity="0"/>' +
      '<stop offset=".45" stop-opacity="0"/><stop offset=".8" stop-opacity=".74"/>' +
      '<stop offset="1" stop-opacity=".94"/></linearGradient>' +
      '<radialGradient id="flare" cx="0" cy=".57" r=".83"><stop stop-color="#FFAB51"/>' +
      '<stop offset=".44" stop-color="#FF4217" stop-opacity=".55"/><stop offset="1" stop-color="#FB3615" stop-opacity="0"/>' +
      '</radialGradient></defs><rect width="1080" height="1920" fill="url(#wash)"/>';
    var light = .64 * (1 - K.easeOutCubic(f.t / .96));
    if (light > 0) svg += '<rect width="1080" height="1920" fill="url(#flare)" opacity="' + light + '"/>';
    // Elapsed time is relative to the edited clip. No camera or date metadata is inferred.
    var sec = Math.floor(f.t);
    var clock = String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0');
    svg += '<path d="M73 204V144H137M943 144H1007V204M73 1616V1676H137M943 1676H1007V1616" ' +
      'fill="none" stroke="#FFFAEC" stroke-opacity=".74" stroke-width="3"/>' +
      T.line(clock, 539, 1668, 28, '#F6F0DE', 274, 'monospace', 500, 'middle');
    if (f.title.length && f.t < 3.2) {
      var p = K.easeOutCubic(f.t / .45) * K.clamp01((3.2 - f.t) / .55);
      svg += '<g opacity="' + p + '" transform="translate(0 ' + (p - 1) * 12 + ')">' +
        T.line(f.title.join(' ').toUpperCase(), 540, 1198, 106, '#FFFCF4', 820, condensed, 900, 'middle') + '</g>';
    }
    if (f.main) {
      var cjk = /[\u3040-\u9fff]/.test(f.main);
      var main = T.block(f.main, 'primary', 535, f.source ? 1357 : 1430, 822,
        cjk ? 58 : 80, 87, amber, italic, 400, 'middle');
      var sub = T.block(f.source, 'source', 535, main.next - 10, 814, 42, 52, '#FFFDF6', T.sans, 500, 'middle');
      svg += '<g stroke="#0C0905" stroke-width="4" paint-order="stroke" stroke-linejoin="round">' +
        main.svg + sub.svg + '</g>';
    }
    return svg;
  }
  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:110, y:1070, w:860, h:156}, {slot:'caption', x:112, y:1260, w:850, h:329}];
  };
})();
