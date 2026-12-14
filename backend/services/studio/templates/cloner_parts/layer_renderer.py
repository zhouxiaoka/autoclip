"""Layout text slots in canvas coordinates. Dialogue owns its safe band."""

LAYER_JS = r"""
    var layers = CFG.layers || [];
    var alignCaption = CFG.spec.geometry.align;
    var hasTitle = layers.some(function(l) { return l.role === 'title'; });
    var baseY = CFG.spec.geometry.anchor_y;
    var anchorY = Math.max(isLandscape ? 0.50 : 0.56, Math.min(0.88, baseY));
    var band = CFG.spec.font.size_px * fScale * CFG.spec.geometry.max_rows * CFG.spec.geometry.line_height / 2 + 20;
    var occupied = [[H * anchorY - band, H * anchorY + band]];
    if (!hasTitle && CFG.headerStyle !== 'none' && topText) occupied.push([0, Math.max(218, H*0.18)]);
    // Keep upper corners clear for existing landscape nameplates and channel marks.
    layers.forEach(function(l) {
      var margin = isLandscape && l.y <= 0.25 ? 0.20 : 0.06;
      var available = W * Math.min(l.width, 1 - 2*margin);
      var content = (l.role === 'title' ? lines.join(' ') : state.kicker || '').trim();
      if (!content) return;
      var family = l.family === 'serif' ? 'Georgia,serif' : l.family === 'mono' ? 'monospace' : 'sans-serif';
      mctx.font = '800 ' + l.size + 'px ' + family;
      var size = Math.min(l.size, l.size * available / Math.max(1,mctx.measureText(content).width));
      var pad = size * 0.65 + 8;
      var y = Math.max(pad, Math.min(H-pad,l.y*H));
      var candidates = [y];
      occupied.forEach(function(b) { candidates.push(b[0]-pad,b[1]+pad); });
      y = candidates.sort(function(a,b){return Math.abs(a-y)-Math.abs(b-y);}).find(function(v){
        return v>=pad && v<=H-pad && occupied.every(function(b){return v+pad<=b[0] || v-pad>=b[1];});
      });
      if (y == null) return;
      occupied.push([y-pad,y+pad]);
      var x = W * (l.align === 'center' ? 0.5 : l.align === 'left' ? margin : 1-margin);
      var align = l.align === 'center' ? 'middle' : l.align === 'left' ? 'start' : 'end';
      parts.push('<text data-slot="'+l.role+'" x="'+x+'" y="'+y+'" dominant-baseline="central" text-anchor="'+align+
        '" font-size="'+size+'" font-weight="800" font-family="'+family+'" fill="'+l.color+'">'+esc(content)+'</text>');
    });
"""
