(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var gold = '#F0C97E', light = '#FFF4D7';
  var panel = '<defs><radialGradient id="velvet" cy=".5" r=".85">' +
    '<stop stop-color="#184236"/><stop offset="1" stop-color="#081D1C"/></radialGradient></defs>' +
    '<rect width="1080" height="656" fill="url(#velvet)"/><rect y="1264" width="1080" height="656" fill="url(#velvet)"/>' +
    '<g fill="none" stroke="' + gold + '" stroke-width="3">' +
    '<path d="M48 656V130h51V76H981v54h51V656M48 1264V1790h51v54H981v-54h51V1264"/>' +
    '<path d="M69 656V150h51V97H960v53h51V656M69 1264V1770h51v53H960v-53h51V1264"/>' +
    '<path d="M0 649H1080M0 1271H1080M138 544H451l24 24H605l24-24H942"/></g>';
  function fan(x, y, openness, scale) {
    var svg = '<g transform="translate(' + x + ' ' + y + ') scale(' + scale + ')" fill="' + gold + '">';
    for (var i = -6; i <= 6; i++) {
      var height = 153-7*Math.abs(i);
      svg += '<path transform="rotate(' + i*11*openness + ')" d="M0 0L-9 -' + (height-17) +
        'L0 -' + height + 'L9 -' + (height-17) + 'Z"/>';
    }
    return svg + '<circle r="8"/></g>';
  }
  function draw(f) {
    var svg = panel + fan(540, 301, .24+.76*K.easeOutCubic(f.t/.75), 1);
    svg += T.line(f.title.join(' '), 540, 472, 155, light, 805, serif, 400, 'middle') +
      T.line(f.kicker, 540, 625, 36, gold, 754, T.sans, 500, 'middle');
    if (f.main) {
      var p = K.easeOutCubic(f.age/.38);
      var main = T.block(f.main, 'primary', 536, 1416, 813, 84, 95, light, italic, 400, 'middle');
      svg += '<g opacity="' + (.67+.33*p) + '">' + main.svg + '</g>' +
        T.block(f.source, 'source', 536, main.next-6, 817, 45, 54, gold, T.sans, 500, 'middle').svg;
      svg += fan(540, 1780, .4+.6*p, .55);
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:50, y:73, w:980, h:579}, {slot:'caption', x:72, y:1292, w:929, h:503}];
  };
})();
