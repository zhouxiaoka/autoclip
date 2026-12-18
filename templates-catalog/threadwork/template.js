(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var font = "'Poppins-ExtraBold', " + T.sans;
  var navy = '#21243A', flax = '#FFF0CD', berry = '#8A2949';
  var trim = '<defs><pattern id="weave" width="96" height="48" patternUnits="userSpaceOnUse">' +
    '<path fill="#B82D52" d="M0 0H96V48H0Z"/><path fill="#FFBC38" d="M0 24L24 0L48 24L24 48Z"/>' +
    '<path fill="#127764" d="M48 24L72 0L96 24L72 48Z"/>' +
    '<path fill="' + flax + '" d="M12 24L24 12L36 24L24 36ZM60 24L72 12L84 24L72 36Z"/></pattern>' +
    '<pattern id="linen" width="8" height="8" patternUnits="userSpaceOnUse">' +
    '<rect width="8" height="8" fill="' + flax + '"/><path d="M0 0H8V8" fill="none" stroke="#D9B998" stroke-width="2"/></pattern></defs>';
  function draw(f) {
    var svg = trim;
    if (f.title.length) {
      svg += '<g transform="rotate(-3 540 270)">' +
        '<rect x="84" y="158" width="912" height="212" rx="17" fill="' + navy + '"/>' +
        '<rect x="103" y="177" width="874" height="174" rx="7" fill="none" stroke="' + flax +
        '" stroke-width="4" stroke-dasharray="12 9"/>' +
        T.line(f.title.join(' '), 540, 301, 107, flax, 737, font, 800, 'middle') +
        '<path d="M60 213h82v110H60ZM937 213h82v110H937Z" fill="url(#weave)"/></g>';
    }
    if (f.main) {
      var main = caption(f.main, 'primary', 533, 1418, 800, 63, 79, navy, font, 800, 'middle');
      var sub = caption(f.source, 'source', 533, main.next, 800, 45, 55, berry, T.sans, 600, 'middle');
      var bottom = sub.next+34;
      var reach = K.easeOutCubic(f.age/.48);
      svg += '<rect x="0" y="1284" width="1080" height="51" fill="url(#weave)"/>' +
        '<rect x="69" y="1268" width="928" height="' + (bottom-1268) + '" rx="22" fill="url(#linen)"/>' +
        '<rect x="86" y="1285" width="894" height="' + (bottom-1302) + '" rx="14" fill="none" stroke="' +
        berry + '" stroke-width="4" stroke-dasharray="14 9"/>' +
        '<path d="M129 1321H937" stroke="' + berry + '" stroke-width="5" stroke-dasharray="22 10" ' +
        'stroke-dashoffset="' + (32*(1-reach)) + '"/>' + main.svg + sub.svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:52, y:122, w:980, h:282}, {slot:'caption', x:68, y:1260, w:930, h:431}];
  };
})();
