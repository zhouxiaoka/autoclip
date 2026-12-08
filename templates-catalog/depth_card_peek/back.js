(function () {
  'use strict';
  var state = {};
  var root = document.getElementById('stage');
  var K = window.ACSvgKit;
  var SANS = K.SANS, POSTER = K.POSTER;
  var esc = K.esc, clamp01 = K.clamp01, easeOutQuint = K.easeOutQuint, easeOutCubic = K.easeOutCubic, spring = K.spring, measureW = K.measureW, cueText = K.cueText, wrapLines = K.wrapLines, momentStart = K.momentStart, momentEnd = K.momentEnd;
  function pickFocalIndex(w) { return K.pickFocalIndex(w, { this: 1, just: 1 }); }
  function momentIndex(t) { return K.momentIndex(state, t, false); }

  window.setData = function (fill) { state = fill || {}; };

  window.renderFrame = function (tSeconds) {
    var t = Number(tSeconds) || 0;
    var vars = state.vars || {};
    if (vars.depth_enabled === false) {
      K.renderSvg(root, '');
      return 'CARD_B_OFF';
    }
    var accent = (typeof vars.accent_color === 'string' && vars.accent_color) ? vars.accent_color : '#10B981';
    var lines = (state.title_lines || []).filter(Boolean);
    var metric = lines[0] || '+240% ARR';
    var sub = lines[1] || '90-Day Organic Growth';
    var kicker = (state.kicker || 'LIVE METRIC').toUpperCase();

    // Card peeks smoothly up from behind the speaker's crown/shoulders (0.2s..6.8s) then tucks cleanly back down!
    var inP = spring(Math.max(0, t - 0.15), 0.42);
    var outP = t > 6.8 ? easeOutCubic(Math.max(0, 7.6 - t) / 0.8) : 1.0;
    var vis = Math.min(easeOutCubic(Math.max(0, t - 0.1) / 0.25), outP);
    if (vis <= 0.02) {
      K.renderSvg(root, '');
      return 'CARD_B_IDLE';
    }
    var lineP = easeOutCubic(Math.max(0, t - 0.35) / 1.4);
    var dashOff = Math.round(320 * (1 - lineP));
    var dy = (1 - easeOutQuint(Math.max(0, t - 0.15) / 0.42)) * 90 + (1 - outP) * 70;
    var sc = 0.92 + 0.08 * inP;

    // Positioned at y=360 (top 75% crystal clear above head, lower 25% naturally tucked behind hair/shoulders!)
    var svg = '<defs><filter id="csh" x="-20%" y="-20%" width="140%" height="140%"><feDropShadow dx="0" dy="14" stdDeviation="20" flood-color="#000" flood-opacity="0.58"/></filter></defs>'
      + '<g transform="translate(540,' + (365 + dy).toFixed(1) + ') scale(' + sc.toFixed(3) + ')" opacity="' + vis.toFixed(2) + '" filter="url(#csh)">'
      + '<rect x="-430" y="-130" width="860" height="260" rx="28" fill="#0B0F19" fill-opacity="0.92" stroke="' + accent + '" stroke-opacity="0.55" stroke-width="2.5"/>'
      + '<circle cx="-376" cy="-76" r="8" fill="' + accent + '"/>'
      + '<text x="-356" y="-68" font-family="' + SANS + '" font-size="24" font-weight="700" letter-spacing="2.5" fill="' + accent + '">' + esc(kicker) + '</text>'
      + '<text x="-382" y="2" font-family="' + SANS + '" font-size="68" font-weight="700" letter-spacing="-1.5" fill="#FFFFFF">' + esc(metric) + '</text>'
      + '<text x="-382" y="48" font-family="' + SANS + '" font-size="26" font-weight="500" fill="#94A3B8">' + esc(sub) + '</text>'
      + '<polyline points="90,56 155,34 215,44 285,-12 375,-68" fill="none" stroke="' + accent + '" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="320" stroke-dashoffset="' + dashOff + '"/>'
      + '<circle cx="375" cy="-68" r="9" fill="' + accent + '" opacity="' + (lineP > 0.9 ? '1' : '0') + '"/>'
      + '</g>';
    K.renderSvg(root, svg);
    return 'CPB:' + Math.round(vis * 25) + ':' + Math.round(lineP * 25) + ':' + Math.round(dy);
  };
  window.occupiedRects = function () { return [{ slot: 'hook', x: 110, y: 230, w: 860, h: 270 }]; };
})();
