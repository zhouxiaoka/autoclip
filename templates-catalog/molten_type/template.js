(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var poster = "'Anton-Regular', " + T.sans;
  var condensed = "'BarlowCondensed-Black', " + T.sans;
  var copper = '#FF9D4A';
  var gradient = '<defs><linearGradient id="steel" x2="0" y2="1">' +
    '<stop stop-color="#B0B7C3"/><stop offset=".17" stop-color="#FFFFFF"/>' +
    '<stop offset=".44" stop-color="#747786"/><stop offset=".48" stop-color="#F9F8E7"/>' +
    '<stop offset=".5" stop-color="#281313"/><stop offset=".62" stop-color="#BB3F15"/>' +
    '<stop offset=".83" stop-color="#FFDDA1"/><stop offset="1" stop-color="#FF742E"/></linearGradient>' +
    '<linearGradient id="coal" x2="0" y2="1"><stop stop-color="#070305" stop-opacity=".68"/>' +
    '<stop offset=".4" stop-opacity="0"/><stop offset=".59" stop-opacity="0"/>' +
    '<stop offset=".735" stop-color="#0A0508" stop-opacity=".93"/><stop offset="1" stop-color="#090408"/></linearGradient>' +
    '</defs><rect width="1080" height="1920" fill="url(#coal)"/>';
  function draw(f) {
    var svg = gradient + T.line(f.kicker.toUpperCase(), 540, 193, 47, copper, 714, condensed, 900, 'middle');
    if (f.title.length) {
      var title = f.title.join(' ').toUpperCase();
      var width = Math.min(866, K.measureW(title, 332, 400, poster));
      var sweep = K.easeOutCubic(f.t/.91);
      svg += '<g transform="translate(0 ' + (25*(1-sweep)) + ')" stroke-linejoin="round" paint-order="stroke">' +
        '<g stroke="#912809" stroke-width="13">' +
        T.line(title, 540, 542, 332, '#772310', 866, poster, 400, 'middle') + '</g>' +
        '<g stroke="#FFD59D" stroke-width="6">' +
        T.line(title, 540, 522, 332, 'url(#steel)', 866, poster, 400, 'middle') + '</g></g>';
      var glow = Math.sin(Math.PI*sweep);
      svg += '<g transform="translate(' + (540+(sweep-.5)*width) + ' 399) scale(' + glow + ')">' +
        '<path d="M-165 0L-9 -7L0 -71L8 -7L165 0L8 7L0 71L-9 7Z" fill="white"/></g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 529, 1427, 833, 84, 92, '#FFF9F1', condensed, 900, 'middle');
      var p = K.easeOutQuint(f.age/.26);
      svg += '<g transform="translate(530 1302) scale(' + p + ' 1)" fill="#FF6520">' +
        '<path d="M-106 0H-8L-22 18H-120ZM10 0H110L96 18H-4Z"/></g>' +
        main.svg + caption(f.source, 'source', 529, main.next, 834, 46, 55, '#FFBE87', T.sans, 600, 'middle').svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:79, y:125, w:924, h:452}, {slot:'caption', x:95, y:1290, w:872, h:404}];
  };
})();
