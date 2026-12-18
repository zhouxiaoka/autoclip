(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var display = "'BarlowCondensed-Black', " + T.sans;
  var mono = "Menlo, Consolas, 'Courier New', " + T.sans;
  var mint = '#80FFD0', white = '#F3FFF9', sea = '#032526';
  var scope = '<defs><linearGradient id="screen" x2="0" y2="1">' +
    '<stop stop-color="#021E21" stop-opacity=".91"/><stop offset=".37" stop-color="#07363C" stop-opacity=".04"/>' +
    '<stop offset=".52" stop-color="#052A32" stop-opacity="0"/><stop offset=".72" stop-color="#011D22" stop-opacity=".91"/>' +
    '<stop offset="1" stop-color="#001418"/></linearGradient></defs>' +
    '<rect width="1080" height="1920" fill="url(#screen)"/>';
  var ticks = '';
  for (var i=0; i<60; i++) ticks += '<path transform="rotate(' + 6*i + ')" d="M0 -124v' + (i%5 ? 6 : 14) + '"/>';
  var beam = '';
  for (var j=1; j<=15; j++) beam += '<path fill="' + mint + '" d="M0 0L0 -104L-8 -104Z" ' +
    'opacity="' + (j*.036) + '" transform="rotate(' + (j-15)*4 + ')"/>';
  function draw(f) {
    var svg = scope + '<g transform="translate(223 276)">' +
      '<circle r="130" fill="' + sea + '"/><g fill="none" stroke="' + mint + '" stroke-width="2">' +
      ticks + '<circle r="103"/><circle r="68"/><circle r="34"/><path d="M-103 0H103M0 -103V103"/></g>' +
      '<g transform="rotate(' + f.t*111 + ')">' + beam + '<path d="M0 0V-104" stroke="' + mint +
      '" stroke-width="4"/></g><circle r="7" fill="' + white + '"/></g>';
    svg += T.line(f.title.join(' ').toUpperCase(), 389, 318, 133, white, 581, display, 900) +
      '<path d="M394 358H970" stroke="' + mint + '" stroke-width="4"/>' +
      T.line(f.kicker, 393, 420, 38, mint, 551, mono, 700);
    if (f.main) {
      var main = caption(f.main, 'primary', 114, 1413, 816, 61, 79, white, mono, 700);
      svg += '<path fill="none" stroke="' + mint + '" stroke-width="6" d="M72 1374v-70H142M928 1304h63v70"/>' +
        main.svg + caption(f.source, 'source', 116, main.next, 809, 46, 55, mint, T.sans, 500).svg;
      var elapsed = f.duration > 0 ? K.clamp01(f.t/f.duration) : 0;
      svg += '<path stroke="#36605F" stroke-width="6" d="M110 1694H946"/>' +
        '<rect x="110" y="1691" height="6" width="' + (836*elapsed) + '" fill="' + mint + '"/>' +
        '<path transform="translate(' + (110+836*elapsed) + ' 1694)" fill="' + mint + '" d="M-12 16V-16H12V16Z"/>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:86, y:138, w:901, h:302}, {slot:'caption', x:64, y:1296, w:937, h:421}];
  };
})();
