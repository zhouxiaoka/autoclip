(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType, caption = window.ACWordBlock;
  var serif = "'InstrumentSerif-Regular', 'Songti SC', SimSun, serif";
  var italic = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var ivory = '#FFFAF0', ink = '#42304A';
  var land = '<defs><linearGradient id="dawn" x2=".18" y2="1">' +
    '<stop stop-color="#E9D5F1"/><stop offset="1" stop-color="#FFE4CA"/></linearGradient></defs>' +
    '<path fill="url(#dawn)" d="M0 0H1080V656H0Z"/>' +
    '<path fill="' + ink + '" d="M0 1264H1080V1920H0Z"/>' +
    '<path fill="#795479" d="M0 1920V1664L325 1847L593 1791L828 1842L1080 1685V1920Z"/>' +
    '<path fill="#B97E96" d="M0 1920V1802L314 1764L641 1920ZM512 1920L911 1779L1080 1755V1920Z"/>' +
    '<path fill="#F7AB98" d="M0 1920V1790L245 1868L413 1851L695 1920ZM688 1920L1080 1784V1920Z"/>';
  function crane(p) {
    return '<g transform="translate(543 ' + (249-14*p) + ')">' +
      '<path fill="#9D4C64" d="M-34 22L83 -98L55 48Z"/>' +
      '<path fill="#C05258" d="M-47 22L-121 -73L-97 -63L1 14L186 -28L47 55Z"/>' +
      '<path fill="#F08065" d="M-121 -73L-163 -45L-97 -63L-55 9ZM45 55L186 -28L77 17Z"/>' +
      '<g transform="skewX(' + (8*p) + ') scale(1 ' + (.76+.24*p) + ')">' +
      '<path fill="#F38A70" d="M-55 10L-74 -143L56 27L-9 46Z"/>' +
      '<path fill="#E36655" d="M-74 -143L-8 47L-53 11Z"/></g>' +
      '<path fill="#753555" d="M-55 10L47 55L-10 77Z"/><path fill="#B44E55" d="M-55 10L-10 77L-38 36Z"/></g>';
  }
  function draw(f) {
    var p = K.easeOutCubic(f.t/.89);
    var svg = land + crane(p) + T.line(f.title.join(' '), 540, 485, 156, ink, 868, serif, 400, 'middle') +
      T.line(f.kicker, 540, 551, 33, ink, 480, T.sans, 500, 'middle');
    svg += '<g transform="translate(0 ' + (30*(1-p)) + ')">' +
      '<path fill="#D28E9D" d="M0 661V475L214 591L365 542L644 646L963 510L1080 564V661Z"/>' +
      '<path fill="#9D6384" d="M0 661V566L248 658L365 542L411 661ZM588 661L963 510L844 661Z"/>' +
      '<path fill="#593E63" d="M0 661V586L200 628L381 594L586 655L743 609L936 591L1080 522V661Z"/></g>';
    if (f.main) {
      var main = caption(f.main, 'primary', 533, 1415, 823, 79, 94, ivory, italic, 400, 'middle');
      var q = K.easeOutQuint(f.age/.43);
      svg += '<g transform="translate(0 ' + 12*(1-q) + ')">' + main.svg + '</g>' +
        caption(f.source, 'source', 533, main.next-5, 821, 45, 55, '#FFD1BF', T.sans, 500, 'middle').svg;
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:68, y:97, w:948, h:560}, {slot:'caption', x:99, y:1322, w:870, h:371}];
  };
})();
