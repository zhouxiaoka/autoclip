(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var fast = "'BarlowCondensed-BlackItalic', " + T.sans;
  var lime = '#C7FF19', night = '#101618';
  var shade = '<defs><linearGradient id="track" x2="0" y2="1">' +
    '<stop stop-color="#050912" stop-opacity=".92"/><stop offset=".28" stop-opacity="0"/>' +
    '<stop offset=".61" stop-opacity="0"/><stop offset=".86" stop-color="#080C12" stop-opacity=".83"/>' +
    '<stop offset="1" stop-color="#040611"/></linearGradient>' +
    '<pattern id="flag" width="42" height="42" patternUnits="userSpaceOnUse">' +
    '<path fill="#FFF" d="M0 0H21V21H0ZM21 21H42V42H21Z"/></pattern></defs>' +
    '<rect width="1080" height="1920" fill="url(#track)"/>';

  function draw(f) {
    var svg = shade;
    if (f.title.length) {
      svg += '<g transform="translate(91 153) skewX(-15)">' +
        '<path d="M0 0H147V84H0Z" fill="url(#flag)"/></g>' +
        T.line(f.title.join(' ').toUpperCase(), 254, 233, 105, '#FFFFFF', 711, fast, 900);
    }
    if (f.main) {
      var slide = K.easeOutQuint(f.age / .24);
      var main = T.block(f.main.toUpperCase(), 'primary', 133, 1353, 769, 94, 102, night, fast, 900);
      var h = main.next - 1353 + 48;
      var sub = T.block(f.source, 'source', 101, 1246 + h + 64, 841, 47, 58, '#FFFFFF', T.sans, 700);
      // Keep the upper edge low for one-line captions but clear the progress strip.
      var drop = Math.min(212, 1680 - (f.source ? sub.next - 36 : 1246 + h));
      svg += '<g transform="translate(0 ' + drop + ')"><g transform="translate(' + (slide - 1) * 94 + ' 0)">' +
        '<g transform="translate(111 1246) skewX(-13)">' +
        '<path d="M0 0H862v' + h + 'H0Z M-36 0h22v' + h + 'h-22Z" fill="' + lime + '"/></g>' +
        main.svg + '</g>' + sub.svg + '</g>';
    }
    if (f.duration > 0) {
      var progress = K.clamp01(f.t / f.duration);
      svg += '<g transform="translate(104 1708) skewX(-18)">' +
        '<path d="M0 0H750" stroke="#FFFFFF" stroke-opacity=".4" stroke-width="12" stroke-dasharray="22 8"/>' +
        '<path d="M0 0H' + 750 * progress + '" stroke="' + lime + '" stroke-width="12" stroke-dasharray="22 8"/>' +
        '<path d="M777 -20l18 20-18 20M805 -20l18 20-18 20" fill="none" stroke="#FFFFFF" stroke-width="10"/></g>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:66, y:137, w:908, h:124}, {slot:'caption', x:44, y:1230, w:935, h:464}];
  };
})();
