(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var title = "'Anton-Regular', " + T.sans;
  var type = "Menlo, Consolas, 'Courier New', " + T.sans;
  var ink = '#25251E', paper = '#FAF3DA', rust = '#A93319';
  var folder = '<path fill="#2F302A" d="M0 0H1080V656H0ZM0 1264H1080V1920H0Z"/>' +
    '<path fill="#D2AD71" d="M0 656V284H522L590 166Q596 148 624 148H963Q982 148 982 173V283H1080V656Z"/>' +
    '<path fill="#E6C78D" d="M0 656V146H395L483 270H1080V656Z"/>' +
    '<path fill="' + paper + '" d="M60 656V323H1020V656ZM60 1264H1020V1781H60Z"/>' +
    '<path stroke="#BBAC8F" stroke-width="3" d="M98 601H980M98 1679H980M98 1691H980"/>' +
    '<path stroke="#444338" stroke-width="10" fill="none" stroke-linecap="round" transform="rotate(-14 881 321)" ' +
    'd="M846 313V234a40 40 0 0 1 80 0v156a28 28 0 0 1-56 0V247a15 15 0 0 1 30 0v118"/>' +
    '<path fill="#34362D" d="M64 184h224v12H64Zm0 25h143v12H64Z"/>';
  function draw(f) {
    var p = K.easeOutQuint(f.t/.68);
    var svg = folder + T.line(f.kicker.toUpperCase(), 101, 397, 40, rust, 707, type, 700) +
      T.line(f.title.join(' ').toUpperCase(), 100, 561, 165, ink, 874, title, 400);
    if (f.title.length && p<1) {
      svg += '<rect x="' + (91+896*p) + '" y="414" width="' + (896*(1-p)) + '" height="171" fill="' + ink + '"/>';
    }
    if (f.main) {
      var main = T.block(f.main, 'primary', 110, 1391, 832, 61, 83, ink, type, 700);
      var rows = T.rows(f.main, 832, 61, type, 700);
      var w = Math.min(856, K.measureW(rows[0], 61, 700, type)+27);
      svg += '<path fill="#F9D757" transform="translate(97 1337) rotate(-.45) scale(' +
        w*K.easeOutCubic(f.age/.33) + ' 1)" d="M0 0H1V72H0Z"/>' + main.svg +
        T.block(f.source, 'source', 111, main.next, 837, 45, 56, rust, T.sans, 600).svg;
    }
    if (f.cue && f.cue.speaker) {
      svg += T.line(f.cue.speaker, 108, 1751, 39, ink, 818, type, 700);
    }
    return svg;
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:57, y:140, w:962, h:514}, {slot:'caption', x:58, y:1264, w:963, h:517}];
  };
})();
