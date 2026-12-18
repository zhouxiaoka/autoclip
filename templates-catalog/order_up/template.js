(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var heavy = "'Poppins-ExtraBold', " + T.sans;
  var mono = "Menlo, Consolas, 'Courier New', " + T.sans;
  var tomato = '#B8341C', pine = '#123D30', cream = '#FFFAE8';
  var teeth = '';
  for (var i = 0; i < 28; i++) teeth += 'l16 14 16-14';
  var sign = '<g transform="rotate(-4 540 283)">' +
    '<rect x="103" y="179" width="874" height="212" rx="106" fill="' + pine + '"/>' +
    '<rect x="103" y="165" width="874" height="212" rx="106" fill="' + cream + '" stroke="' + pine + '" stroke-width="9"/>' +
    '<path d="M167 272h135q-10 61-68 61t-67-61M151 251h165v12H151Z" fill="' + tomato + '"/>';

  function draw(f) {
    var svg = '';
    if (f.title.length) {
      var rise = Math.sin(f.t*4)*7;
      svg = sign + '<path d="M205 234q-16-12 0-30M235 234q-18-14 1-39M266 234q-14-14 0-28" ' +
        'transform="translate(0 ' + rise + ')" fill="none" stroke="' + tomato + '" stroke-width="10" stroke-linecap="round"/>' +
        T.line(f.title.join(' '), 623, 315, 122, pine, 577, heavy, 800, 'middle') + '</g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 529, 1412, 787, 60, 78, pine, mono, 700, 'middle');
      var source = caption(f.source, 'source', 529, main.next, 786, 45, 56, tomato, T.sans, 600, 'middle');
      var height = source.next - 1265;
      var offset = 20*(1-K.easeOutCubic(f.age/.24));
      svg += '<rect x="51" y="1254" width="958" height="60" rx="28" fill="' + pine + '"/>' +
        '<path stroke="#061E12" stroke-width="18" stroke-linecap="round" d="M74 1294H987"/>' +
        '<g transform="translate(0 ' + (-offset) + ')">' +
        '<path d="M82 1294v' + height + teeth + 'V1294Z" fill="' + cream + '"/>' +
        '<path stroke="' + pine + '" stroke-width="4" stroke-dasharray="13 11" d="M121 1321H934M121 ' +
        (height+1265) + 'H934"/>' + main.svg + source.svg + '</g>';
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:70, y:109, w:936, h:340}, {slot:'caption', x:49, y:1245, w:967, h:517}];
  };
})();
