(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER, SERIF = K.SERIF, SERIF_I = K.SERIF_I;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText;
  var pickFocalIndex = K.pickFocalIndex;
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var lang = state.audience_language || 'en';
    var moment = window.ACTemplate ? window.ACTemplate.momentAt(state, t) : null;
    var raw = cueText(moment, lang);
    var svg = '<defs><filter id="sh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="5" stdDeviation="10" flood-color="#000" flood-opacity="0.62"/></filter></defs>';

    var capD = 'ZEN_F_IDLE';
    if (raw) {
      var mStart = (moment && (moment.t0 != null ? moment.t0 : moment.start)) || 0;
      var mAge = Math.max(0, t - mStart);
      var words = raw.split(/\s+/).filter(Boolean);
      var fIdx = pickFocalIndex(words);
      var focal = words[fIdx] || words[0];
      var pre = words.slice(0, fIdx).join(' ');
      var post = words.slice(fIdx + 1).join(' ');
      var p1 = easeOutQuint(mAge / 0.28);
      var p2 = easeOutQuint(Math.max(0, mAge - 0.10) / 0.30);
      var vars = state.vars || {};
      var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#F5F0E6';
      var fScale = ({ S: 0.86, M: 1.0, L: 1.15 })[String(vars.font_scale || 'M').toUpperCase()] || 1.0;

      if (pre) {
        svg += '<text x="540" y="1325" text-anchor="middle" font-family="' + SANS + '" font-size="' + Math.round(44 * fScale) + '" font-weight="600" fill="#FFFFFF" opacity="' + p1.toFixed(2) + '" filter="url(#sh)">' + esc(pre) + '</text>';
      }
      var fsz = Math.round(132 * fScale);
      var fw = measureW(focal, fsz, 400, SERIF_I, true);
      if (fw > 880) fsz = Math.max(82, Math.floor((fsz * 880) / fw));
      svg += '<g transform="translate(540,' + (1438 + (1 - p2) * 16).toFixed(1) + ')" opacity="' + p2.toFixed(2) + '" filter="url(#sh)">'
        + '<text x="0" y="0" text-anchor="middle" font-family="' + SERIF_I + '" font-size="' + fsz + '" font-style="italic" font-weight="400" fill="' + accent + '">' + esc(focal) + '</text></g>';
      if (post) {
        svg += '<text x="540" y="1508" text-anchor="middle" font-family="' + SANS + '" font-size="' + Math.round(38 * fScale) + '" font-weight="500" fill="#F4F4F5" opacity="' + p2.toFixed(2) + '" filter="url(#sh)">' + esc(post) + '</text>';
      }
      capD = 'ZF:' + raw + '@' + Math.round(p2 * 20);
    }
    K.renderSvg(root, svg);
    return capD;
  };
  window.occupiedRects = function () { return [{ slot: 'caption', x: 80, y: 1270, w: 920, h: 270 }]; };
})();
