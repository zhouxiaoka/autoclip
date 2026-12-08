(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, SCRIPT = K.SCRIPT, HAND = K.HAND;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines;
  function pickFocalIndex(w) { return K.pickFocalIndex(w, { this: 1, just: 1 }); }
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var titleLines = (state.title_lines || []).filter(Boolean);
    var kicker = (state.kicker || 'LAST 30 DAYS').trim();
    var headline = titleLines[0] || '164.4K · $41.2K';
    var subline = titleLines[1] || 'Organic Channel Growth';

    var svg = '<defs>'
      + '<filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="8" stdDeviation="14" flood-color="#000" flood-opacity="0.55"/></filter>'
      + '</defs>';

    // Upper face-safe compact dark translucent IG-style KPI metrics pill (y=170..350)
    var cardP = spring(t, 0.34);
    var cardSc = 0.92 + 0.08 * cardP;
    var countP = easeOutCubic(Math.min(1, t / 1.4));
    // Subtle animated trend sparkline progress
    var dashOff = Math.round(160 * (1 - countP));

    var vars = state.vars || {};
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#22C55E';
    var fScale = ({ S: 0.86, M: 1.0, L: 1.15 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;

    svg += '<g transform="translate(540,256) scale(' + cardSc.toFixed(3) + ')" opacity="' + easeOutCubic(t / 0.2).toFixed(2) + '" filter="url(#sh)">'
      + '<rect x="-410" y="-88" width="820" height="176" rx="28" fill="#101218" fill-opacity="0.82" stroke="rgba(255,255,255,0.16)" stroke-width="2"/>'
      + '<circle cx="-364" cy="-42" r="7" fill="' + accent + '"/>'
      + '<text x="-346" y="-35" font-family="' + SANS + '" font-size="22" font-weight="600" letter-spacing="2.2" fill="#A1A1AA">' + esc(kicker.toUpperCase()) + '</text>'
      + '<text x="-368" y="24" font-family="' + SANS + '" font-size="52" font-weight="700" letter-spacing="-1" fill="#FFFFFF">' + esc(headline) + '</text>'
      + '<text x="-368" y="62" font-family="' + SANS + '" font-size="24" font-weight="500" fill="#9CA3AF">' + esc(subline) + '</text>'
      + '<polyline points="190,42 232,26 274,34 316,2 368,-34" fill="none" stroke="' + accent + '" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="160" stroke-dashoffset="' + dashOff + '"/>'
      + '<circle cx="368" cy="-34" r="7" fill="' + accent + '" opacity="' + (countP > 0.9 ? '1' : '0') + '"/>'
      + '</g>';

    // Lower face-safe CRISP WHITE WITH BLACK OUTLINE subtitles
    var capD = 'CARD:' + Math.round(countP * 30);
    if (raw) {
      var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
      var mAge = Math.max(0, t - mStart);
      var sp = 0.88 + 0.12 * spring(mAge, 0.22);
      var csz = Math.round(62 * fScale);
      var lines = wrapLines(raw, 880, csz, 700, SANS, 2);
      var y0 = lines.length === 1 ? 1420 : 1385;
      svg += '<g transform="translate(540,' + y0 + ') scale(' + sp.toFixed(3) + ')">';
      for (var i = 0; i < lines.length; i++) {
        var dy = i * Math.round(76 * fScale);
        svg += '<text x="0" y="' + dy + '" text-anchor="middle" font-family="' + SANS + '" font-size="' + csz + '" font-weight="700" letter-spacing="-0.8" fill="#FFFFFF" stroke="#000000" stroke-width="11" paint-order="stroke" stroke-linejoin="round">' + esc(lines[i]) + '</text>';
      }
      svg += '</g>';
      capD += '|' + raw + '@' + Math.round(sp * 30);
    }

    K.renderSvg(root, svg);
    return capD || 'IDLE';
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 130, y: 168, w: 820, h: 176 }, { slot: 'caption', x: 90, y: 1330, w: 900, h: 160 }]; };
})();
