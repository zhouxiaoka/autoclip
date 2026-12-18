(function () {
  'use strict';
  var K = window.ACSvgKit, T = window.ACType;
  var bold = "'Poppins-Bold', " + T.sans;
  var ink = '#1A1439', bg = '#625BE8', panel = '#E6E4F2';
  var desktop = '<defs><pattern id="screen" width="30" height="30" patternUnits="userSpaceOnUse">' +
    '<circle cx="15" cy="15" r="2" fill="#BBB9FF"/></pattern></defs>' +
    '<path d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z" fill="' + bg + '"/>' +
    '<path d="M0 0H1080V656H0Z M0 1264H1080V1920H0Z" fill="url(#screen)"/>' +
    '<g stroke="' + ink + '" stroke-width="8"><path d="M65 654V157H1031V654" fill="' + ink + '"/>' +
    '<path d="M47 656V137H1010V656Z" fill="' + panel + '"/>' +
    '<path d="M48 218H1010M76 176H795M76 191H795"/><path d="M857 166h32v30h-32z M928 166h32v30h-32z" fill="#FFF"/></g>';
  function key(x, y, width, color, glyph, pressed) {
    var offset = pressed ? 16 : 0;
    return '<g transform="translate(' + x + ' ' + y + ')" stroke="' + ink + '" stroke-width="7">' +
      '<rect width="' + width + '" height="104" rx="14" fill="#302991"/>' +
      '<g transform="translate(0 ' + offset + ')"><rect width="' + width + '" height="84" rx="13" fill="' + color + '"/>' +
      '<path d="' + glyph + '" fill="none" stroke-linejoin="round"/></g></g>';
  }
  function draw(f) {
    var lines = f.title.length === 1 ? T.rows(f.title[0], 810, 110, bold) : f.title;
    var svg = desktop;
    lines.slice(0, 2).forEach(function (s, i) {
      svg += T.line(s, 103, (lines.length > 1 ? 369 : 422) + i * 116, 106, ink, 836, bold);
    });
    var path = f.t < .4 ? 36 * (1 - K.easeOutQuint(f.t / .4)) : 0;
    svg += '<g transform="translate(' + (789 + path) + ' 508) rotate(-12)">' +
      '<path d="M0 0V131L32 99L53 142L79 129L56 88H105Z" stroke="' + ink + '" stroke-width="8" fill="#CCFF8D"/></g>' +
      '<path d="M0 651H1080M0 1269H1080" stroke="' + ink + '" stroke-width="10"/>';
    if (f.main) {
      var main = T.block(f.main, 'primary', 100, 1401, 830, 61, 76, '#FFF', bold);
      svg += main.svg + T.block(f.source, 'source', 101, main.next, 830, 44, 56, '#F0EFFF', T.sans, 500).svg;
    }
    // A single keystroke on cue entry, including after a seek.
    return svg + key(96, 1650, 117, panel, 'M76 42H34L52 23M34 42L52 61') +
      key(232, 1650, 117, panel, 'M35 42H79L60 23M79 42L60 61') +
      key(366, 1650, 372, panel, 'M88 40v13h196V40') +
      key(757, 1650, 182, '#CCFF8D', 'M128 22V50H52L70 32M52 50L70 67', f.main && f.age < .17);
  }

  var renderer = T.create(draw);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = function () {
    return [{slot:'hook', x:48, y:130, w:970, h:525}, {slot:'caption', x:85, y:1310, w:865, h:326}];
  };
})();
