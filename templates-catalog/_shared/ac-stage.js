/* Shared stage lighting, caption entrance and subject-layer helpers. */
(function (global) {
  'use strict';
  var K = global.ACSvgKit;
  function shade(start, end, color, opacity) {
    return '<defs><linearGradient id="shade" x2="0" y2="1">' +
      '<stop stop-color="' + color + '" stop-opacity="0"/>' +
      '<stop offset="1" stop-color="' + color + '" stop-opacity="' + opacity +
      '"/></linearGradient></defs><path fill="url(#shade)" d="M0 ' + start +
      'H1080V' + end + 'H0Z"/><path fill="' + color + '" opacity="' + opacity +
      '" d="M0 ' + end + 'H1080V1920H0Z"/>';
  }
  function rise(age, svg) {
    var p = K.easeOutCubic(age / .32);
    return '<g transform="translate(0 ' + (1-p)*32 + ')" opacity="' + (.32+.68*p) + '">' + svg + '</g>';
  }
  function vars(state, fallback) {
    var v = state.vars || {};
    return {
      color: /^#[a-f0-9]{6}$/i.test(v.accent_color) ? v.accent_color : fallback,
      scale: ({S:.87, M:1, L:1.12})[v.font_scale] || 1,
      depth: v.depth_enabled !== false
    };
  }
  function stripIndex(s) {
    return s.replace(/^(?:\d{1,3}\.\s+|(?:\d{1,3}[)、]|[一二三四五六七八九十百]+、)\s*|#\d{1,3}\s+)(?=\S)/, '');
  }
  function focus(f) {
    var text = stripIndex(f.main);
    var keyed = (f.cue.zh || []).find(function (p) { return p.hl && text.includes(p.hl); });
    var words = text.split(/\s+/);
    var word = keyed ? keyed.hl : words[K.pickFocalIndex(words)];
    return (word || '').replace(/[，。、！：？!?.,:;"”]+$/, '').toUpperCase();
  }
  // Event timing is supplied in output frames. Recompute it on every seek.
  function eventAt(pack, t) {
    // Creator Pack event frames always use its 30 fps clock.
    var frame = Math.floor(t * 30 + .0001);
    var list = pack.events || [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i], age = frame - e.frame;
      var left = e.enter + e.hold + e.exit - age;
      if (age >= 0 && left > 0) {
        return {label: String(e.label || '').trim(), amount: Math.min(1,
          (age+1)/Math.max(1,e.enter), left/Math.max(1,e.exit))};
      }
    }
    return null;
  }
  function gaming(pack, t, accent) {
    var event = eventAt(pack, t), host = String(pack.host || '').trim();
    var svg = host ? global.ACType.line(host, 80, 132, 34, '#FFF', 494, global.ACType.sans, 700) : '';
    if (!event || !event.label) return svg;
    var q = pack.reduced_motion ? 1 : K.easeOutCubic(event.amount);
    return svg + '<g transform="translate(' + (540*q) + ' 1050) rotate(-4)" opacity="' + q + '">' +
      '<path d="M-324 0H336L312 122H-348Z" fill="' + accent + '"/>' +
      global.ACType.line(event.label, 0, 91, 88, '#15101E', 584, "'PackBlack', sans-serif", 900, 'middle') + '</g>';
  }
  global.ACStage = {gaming: gaming, shade: shade, rise: rise, vars: vars, focus: focus, stripIndex: stripIndex};
})(window);
