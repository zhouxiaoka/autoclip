/**
 * Layout text slots in canvas coordinates. Dialogue owns its safe band.
 * Standalone JS asset embedded into synthesized Style Clone templates and
 * syntax-checked in CI via `node --check`.
 */
/* exported renderStyleLayers */
function renderStyleLayers(ctx) {
  var CFG = ctx.CFG;
  var state = ctx.state;
  var t = ctx.t;
  var W = ctx.W;
  var H = ctx.H;
  var isLandscape = ctx.isLandscape;
  var fScale = ctx.fScale;
  var lines = ctx.lines;
  var topText = ctx.topText;
  var parts = ctx.parts;
  var mctx = ctx.mctx;
  var esc = ctx.esc;

  var heading = CFG.spec.motion.heading_ms;
  var visible = !heading || (t * 1000 >= heading[0] && t * 1000 < heading[1]);
  var kicker = CFG.spec.motion.kicker_ms;
  var showKicker = kicker ? (t * 1000 >= kicker[0] && t * 1000 < kicker[1]) : visible;
  // Overlapping headings share a fixed layout even when their entrances
  // are staggered. Reserve both boxes but paint only active layers.
  var overlap = kicker && (!heading || (heading[0] < kicker[1] && kicker[0] < heading[1]));
  function activeLayer(layer) { return layer.role === 'kicker' ? showKicker : visible; }
  var layers = overlap && (visible || showKicker) ? (CFG.layers || []) :
    (CFG.layers || []).filter(activeLayer);
  if (!visible) topText = '';
  var alignCaption = CFG.spec.geometry.align;
  var hasTitle = layers.some(function (l) { return l.role === 'title'; });
  var baseY = CFG.spec.geometry.anchor_y;
  var anchorY = Math.max(isLandscape ? 0.50 : 0.56, Math.min(0.88, baseY));
  var band = CFG.spec.font.size_px * fScale * CFG.spec.geometry.max_rows * CFG.spec.geometry.line_height / 2 + 20;
  // One layout per camera hold. No per-frame face jitter or text chasing.
  var hold = !isLandscape && (state.composition || []).find(function (c) { return c.t0 <= t && t < c.t1; });
  var protectedY = null;
  var safeTop = hold && hold.clear ? Math.max(0.065, hold.clear[0] + 0.015) : 0.065;
  var safeBottom = hold && hold.clear ? Math.min(0.92, hold.clear[1] - 0.015) : 0.92;
  if (hold) {
    // Reserve the central picture on a fitted 16:9 frame, and the face
    // envelope plus a little headroom on a tracked close-up.
    protectedY = hold.mode === 'fit' ? [0.325 * H, 0.675 * H] :
      [Math.max(0, hold.band[0] - 0.045) * H, Math.min(1, hold.band[1] + 0.035) * H];
    if (CFG.spec.font.size_px * fScale < 50) {
      fScale *= Math.min(1.32, 50 / (CFG.spec.font.size_px * fScale));
      band = CFG.spec.font.size_px * fScale * CFG.spec.geometry.max_rows * CFG.spec.geometry.line_height / 2 + 20;
    }
    var below = (protectedY[1] + band) / H;
    var above = (protectedY[0] - band) / H;
    var floorY = safeBottom - 0.01 - band / H;
    if (below <= floorY) anchorY = Math.min(floorY, Math.max(anchorY, below));
    else if (above >= safeTop + band / H) anchorY = Math.min(anchorY, above);
    else anchorY = Math.max(below, Math.min(anchorY, 0.91 - band / H));
  }
  var occupied = [[H * anchorY - band, H * anchorY + band]];
  var layerRects = [{
    slot: 'caption',
    kind: 'caption',
    x: Math.round(W * 0.06),
    y: Math.round(Math.max(0, H * anchorY - band)),
    w: Math.round(W * 0.88),
    h: Math.round(Math.min(H, band * 2)),
  }];
  if (protectedY) occupied.push(protectedY, [0, H * safeTop], [H * safeBottom, H]);
  var headerBand = [0, Math.max(218, H * 0.18)];
  if (!hasTitle && CFG.headerStyle !== 'none' && topText) {
    occupied.push(headerBand);
    layerRects.push({
      slot: 'header',
      kind: 'title',
      x: Math.round(W * 0.06),
      y: Math.round(headerBand[0]),
      w: Math.round(W * 0.88),
      h: Math.round(headerBand[1] - headerBand[0]),
    });
  }
  // Keep upper corners clear for existing landscape nameplates and channel marks.
  layers.forEach(function (l) {
    var margin = isLandscape && l.y <= 0.25 ? 0.20 : 0.06;
    var available = W * Math.min(l.width, 1 - 2 * margin);
    if (hold && l.role === 'title') available = Math.max(available, W * 0.53);
    var rows = l.role === 'title' ? lines.slice(0, 2) : [state.kicker || ''];
    rows = rows.map(function (s) { return s.trim(); }).filter(Boolean);
    if (!rows.length) return;
    if (l.uppercase) rows = rows.map(function (s) { return s.toUpperCase(); });
    var family = l.family === 'serif' ? 'ACLayerserif,Songti SC,Georgia,serif'
      : l.family === 'mono' ? 'monospace' : 'ACLayersans,PingFang SC,sans-serif';
    var slant = l.italic ? 'italic' : 'normal';
    mctx.font = slant + ' ' + l.weight + ' ' + l.size + 'px ' + family;
    var longest = Math.max.apply(null, rows.map(function (s) {
      return (mctx.measureText(s).width + Array.from(s).length * l.track_em * l.size) * l.width_scale;
    }));
    // A short reference badge may receive a longer translated label.
    // Let it grow within its margin before shrinking below minimum type size.
    var readableWidth = longest * 22 / l.size;
    available = Math.min(W * (1 - 2 * margin), Math.max(available, readableWidth));
    var size = Math.min(l.size, l.size * available / Math.max(1, longest));
    var leading = size * 1.18;
    var pad = size * (l.family === 'serif' && l.width_scale < 0.85 ? 0.49 : 0.61) +
      4 + l.stroke_px + leading * (rows.length - 1) / 2;
    // The browser's fallback font can extend past the nominal em box.
    var edgePad = Math.max(pad, size * 0.8 + leading * (rows.length - 1) / 2 + l.stroke_px);
    var y = Math.max(edgePad, Math.min(H - edgePad, l.y * H));
    // Consider the open space above a face before moving a heading below it.
    if (hold && hold.mode === 'fit' && l.role === 'title') {
      // Keep the headline above the picture and speech below it.
      y = H * 0.205;
    }
    var candidates = [y];
    occupied.forEach(function (b) { candidates.push(b[0] - pad, b[1] + pad); });
    function distance(v) {
      // Keep an editorial heading and its small label on the same side of a face.
      var crosses = protectedY && (l.y < 0.5 || hold.mode === 'fit') && v > protectedY[1];
      return Math.abs(v - y) + (crosses ? H : 0);
    }
    y = candidates.sort(function (a, b) { return distance(a) - distance(b); }).find(function (v) {
      return v >= edgePad && v <= H - edgePad && occupied.every(function (b) { return v + pad <= b[0] || v - pad >= b[1]; });
    });
    if (y == null && protectedY) {
      // Retry within the largest free interval before dropping a secondary label.
      var cursor = 0, room = 0, start = 0;
      occupied.slice().sort(function (a, b) { return a[0] - b[0]; }).forEach(function (b) {
        if (b[0] - cursor > room) { room = b[0] - cursor; start = cursor; }
        cursor = Math.max(cursor, b[1]);
      });
      var shrink = Math.min(1, (room - 8) / (2 * edgePad));
      if (size * shrink >= 22) {
        size *= shrink; leading *= shrink; pad = room / 2; y = start + pad;
      }
    }
    if (y == null) return;
    occupied.push([y - pad, y + pad]);
    if (!activeLayer(l)) return;
    var x = W * (l.align === 'center' ? 0.5 : l.align === 'left' ? margin : 1 - margin);
    var align = l.align === 'center' ? 'middle' : l.align === 'left' ? 'start' : 'end';
    rows.forEach(function (content, i) {
      var baseline = y + (i - (rows.length - 1) / 2) * leading;
      var tw = (mctx.measureText(content).width * size / l.size +
        Array.from(content).length * l.track_em * size) * l.width_scale;
      var px = l.plate ? Math.min(W * 0.04, size * 0.24) : 0;
      var left = x - (align === 'middle' ? tw / 2 : align === 'end' ? tw : 0);
      var rectX = Math.max(0, Math.round(left - px));
      var rectY = Math.max(0, Math.round(baseline - size * 0.59));
      var rectW = Math.max(1, Math.round(Math.min(W - rectX, tw + 2 * px)));
      var rectH = Math.max(1, Math.round(Math.min(H - rectY, size * 1.18)));
      layerRects.push({
        slot: l.role || 'title',
        kind: l.role === 'kicker' ? 'badge' : 'title',
        x: rectX,
        y: rectY,
        w: rectW,
        h: rectH,
      });
      if (l.plate) {
        parts.push('<rect data-plate="' + l.role + '" x="' + (left - px) + '" y="' + (baseline - size * 0.59) +
          '" width="' + (tw + 2 * px) + '" height="' + (size * 1.18) + '" fill="' + l.plate + '"/>');
      }
      var shadow = hold && !l.stroke_px && !l.plate ? ' style="filter:drop-shadow(0 2px 5px rgba(0,0,0,.52))"' : '';
      parts.push('<text' + shadow + ' data-slot="' + l.role + '" x="' + x + '" y="' + baseline + '" dominant-baseline="central" text-anchor="' + align +
        '" stroke="#FFFFFF" stroke-width="' + (2 * l.stroke_px * size / l.size) + '" paint-order="stroke" stroke-linejoin="round"' +
        ' transform="translate(' + x + ' 0) scale(' + l.width_scale + ' 1) translate(' + (-x) + ' 0)"' +
        ' font-style="' + slant + '" letter-spacing="' + (l.track_em * size) + '" font-size="' + size + '" font-weight="' + l.weight + '" font-family="' + family + '" fill="' + l.color + '">' + esc(content) + '</text>');
    });
  });

  return {
    hasTitle: hasTitle,
    alignCaption: alignCaption,
    anchorY: anchorY,
    fScale: fScale,
    hold: hold,
    protectedY: protectedY,
    safeTop: safeTop,
    safeBottom: safeBottom,
    occupied: occupied,
    layerRects: layerRects,
    headerBand: headerBand,
    topText: topText,
  };
}
