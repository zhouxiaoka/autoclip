(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var face = "'Poppins-ExtraBold', " + T.sans;
  var cocoa = '#472932', peach = '#FF978A', milk = '#FFFAEA';
  var print = '<g stroke="' + cocoa + '" stroke-width="8" fill="' + peach + '">' +
    '<ellipse cx="-52" cy="-9" rx="15" ry="22" transform="rotate(-26 -52 -9)"/>' +
    '<ellipse cx="-20" cy="-44" rx="16" ry="23"/><ellipse cx="20" cy="-44" rx="16" ry="23"/>' +
    '<ellipse cx="52" cy="-9" rx="15" ry="22" transform="rotate(26 52 -9)"/>' +
    '<path d="M-44 48Q-59 24-20 1Q0-14 20 1Q59 24 44 48C29 69 12 43 0 45S-30 69-44 48Z"/></g>';
  var base = '<defs><pattern id="gingham" width="94" height="94" patternUnits="userSpaceOnUse">' +
    '<rect width="94" height="94" fill="#FFD9C4"/><path fill="#FF998A" opacity=".37" d="M0 0H47V94H0Z"/>' +
    '<path fill="#FF998A" opacity=".37" d="M0 0H94V47H0Z"/></pattern></defs>' +
    '<path d="M0 1920V1454Q155 1412 300 1466T608 1455T1080 1432V1920Z" fill="url(#gingham)"/>';
  function draw(f) {
    var svg = base;
    if (f.title.length) {
      var title = T.line(f.title.join(' '), 540, 349, 155, milk, 803, face, 800, 'middle');
      svg += '<g stroke-linejoin="round" paint-order="stroke fill" transform="rotate(-5 540 289)">' +
        '<g transform="translate(0 16)" stroke="' + cocoa + '" stroke-width="43">' + title + '</g>' +
        '<g stroke="' + cocoa + '" stroke-width="36">' + title + '</g>' +
        '<g stroke="' + peach + '" stroke-width="18">' + title + '</g></g>';
    }
    if (f.main) {
      var main = T.block(f.main, 'primary', 531, 1410, 793, 66, 82, cocoa, face, 800, 'middle');
      var sub = T.block(f.source, 'source', 531, main.next, 790, 45, 55, '#884642', T.sans, 600, 'middle');
      var height = sub.next - 1275;
      var hop = K.spring(f.age,.47);
      svg += '<rect x="62" y="1302" width="939" height="' + height + '" rx="82" fill="' + cocoa + '"/>' +
        '<rect x="62" y="1289" width="939" height="' + height + '" rx="82" fill="' + milk + '" stroke="' + cocoa + '" stroke-width="9"/>' +
        '<g transform="translate(845 ' + (1259+17*(1-hop)) + ') rotate(' + (31*hop) + ') scale(' + (.8+.2*hop) + ')">' +
        print + '</g>' + main.svg + sub.svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:80, y:126, w:920, h:310}, {slot:'caption', x:54, y:1160, w:959, h:590}];
  };
})();
