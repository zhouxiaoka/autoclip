(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var display = "'BarlowCondensed-BlackItalic', " + T.sans;
  var body = "'Poppins-Bold', " + T.sans;
  var navy = '#151332', chalk = '#FFF9E6', orange = '#FF742D';
  var board = '<path fill="' + navy + '" d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z"/>' +
    '<g fill="none" stroke="#534B81" stroke-width="5">' +
    '<path d="M60 656V72H1020V656M308 72V286H772V72M60 1264V1848H1020V1264"/>' +
    '<circle cx="540" cy="286" r="126"/><path d="M92 72V212A448 397 0 0 0 988 212V72"/>' +
    '<path d="M348 1848V1742H732V1848M348 1742A192 110 0 0 1 732 1742" opacity=".45"/></g>' +
    '<path d="M0 637H1080M0 1274H1080" stroke="' + orange + '" stroke-width="19"/>';
  var ball = '<circle r="86" fill="' + orange + '"/>' +
    '<path stroke="' + navy + '" stroke-width="7" fill="none" d="M-86 0H86M0-86V86M-63-60Q-9 0-63 60M63-60Q9 0 63 60"/>';
  function draw(f) {
    var u = (f.t*1.26)%1;
    // A parabolic bounce with a brief squash on contact.
    var lift = 4*u*(1-u);
    var svg = board + '<g transform="translate(832 ' + (254-88*lift) + ') scale(1 ' +
      (.91+.09*K.clamp01(lift*8)) + ') rotate(' + f.t*93 + ')">' + ball + '</g>';
    svg += T.line(f.kicker.toUpperCase(), 106, 249, 63, orange, 498, display, 900);
    var title = f.title.join(' ').toUpperCase();
    svg += '<g transform="translate(' + (-46*(1-K.easeOutQuint(f.t/.53))) + ' 0)">' +
      T.line(title, 84, 540, 226, '#5649A1', 869, display, 900) +
      T.line(title, 94, 524, 226, chalk, 869, display, 900) + '</g>';
    if (f.main) {
      var main = caption(f.main, 'primary', 110, 1420, 822, 66, 80, chalk, body, 700);
      svg += main.svg + caption(f.source, 'source', 111, main.next, 818, 45, 55, '#FFB284', T.sans, 600).svg;
    }
    var progress = f.main ? K.easeOutCubic(f.age/.56) : 1;
    svg += '<g stroke="' + orange + '" stroke-width="9" stroke-linecap="round" fill="none">' +
      '<circle cx="160" cy="1750" r="28"/><path d="M785 1704L839 1758M839 1704L785 1758"/>' +
      '<path d="M235 1758Q402 1641 674 1747" pathLength="1" stroke-dasharray="' + progress + ' 1"/>' +
      '<path d="M650 1693L683 1750L622 1765" opacity="' + progress + '"/></g>';
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:60, y:70, w:960, h:551}, {slot:'caption', x:98, y:1311, w:864, h:367}];
  };
})();
