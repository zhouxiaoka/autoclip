(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var script = "'InstrumentSerif-Italic', 'Songti SC', SimSun, serif";
  var bold = "'Poppins-Bold', " + T.sans;
  var berry = '#812039', cream = '#FFF3CF', pink = '#FFB4C3';
  var awning = '<path d="M0 0H1080V276H0Z" fill="' + cream + '"/>';
  for (var i = 0; i < 10; i++) {
    awning += '<path d="M' + i*108 + ' 0v272a54 54 0 0 0 108 0V0Z" fill="' + (i%2 ? pink : '#E95262') + '"/>';
  }
  var fruit = '<path d="M-34 20Q14 -14 7 -71Q44 -32 38 15" stroke="#395833" stroke-width="7" fill="none"/>' +
    '<path d="M11 -60Q-45 -77 -63 -39Q-21 -25 11 -60" fill="#426F40"/>' +
    '<g fill="#D62345"><circle cx="-36" cy="25" r="33"/><circle cx="37" cy="32" r="34"/></g>' +
    '<path d="M-53 17q4 -10 13 -10M21 25q4 -10 13 -10" stroke="#FFF2E4" stroke-width="7" stroke-linecap="round"/>';

  function draw(f) {
    var svg = awning;
    if (f.title.length) {
      svg += '<rect x="89" y="141" width="902" height="226" rx="113" fill="' + cream +
        '" stroke="' + berry + '" stroke-width="6"/>' +
        '<g transform="translate(209 259) rotate(' + 11*Math.sin(3*f.t) + ')">' + fruit + '</g>' +
        T.line(f.title.join(' '), 302, 303, 136, berry, 613, script, 400);
    }
    if (!f.main) return svg;
    var main = T.block(f.main, 'primary', 528, 1422, 793, 62, 78, berry, bold, 700, 'middle');
    var sub = T.block(f.source, 'source', 528, main.next, 797, 43, 56, '#76384C', T.sans, 500, 'middle');
    var h = sub.next - 1306;
    var y = (1 - K.spring(f.age, .36)) * 29;
    return svg + '<g transform="translate(0 ' + y + ')">' +
      '<rect x="76" y="1330" width="918" height="' + h + '" rx="65" fill="' + berry + '"/>' +
      '<rect x="68" y="1316" width="918" height="' + h + '" rx="65" fill="' + cream +
      '" stroke="' + berry + '" stroke-width="6"/>' +
      '<rect x="85" y="1333" width="884" height="' + (h - 34) + '" rx="51" stroke="#E67985" stroke-width="4" ' +
      'stroke-dasharray="11 10" fill="none"/>' + main.svg + sub.svg + '</g>';
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:86, y:137, w:910, h:236}, {slot:'caption', x:60, y:1300, w:951, h:408}];
  };
})();
