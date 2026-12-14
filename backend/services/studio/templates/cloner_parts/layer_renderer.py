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
      var rows = l.role === 'title' ? lines.slice(0,2) : [state.kicker || ''];
      rows = rows.map(function(s){return s.trim();}).filter(Boolean);
      if (!rows.length) return;
      if (l.uppercase) rows = rows.map(function(s){return s.toUpperCase();});
      var family = l.family === 'serif' ? 'ACLayerserif,Songti SC,Georgia,serif'
        : l.family === 'mono' ? 'monospace' : 'ACLayersans,PingFang SC,sans-serif';
      var slant = l.italic ? 'italic' : 'normal';
      mctx.font = slant + ' ' + l.weight + ' ' + l.size + 'px ' + family;
      var longest = Math.max.apply(null, rows.map(function(s){
        return (mctx.measureText(s).width + Array.from(s).length*l.track_em*l.size)*l.width_scale;
      }));
      // A short reference badge may receive a longer translated label.
      // Let it grow within its margin before shrinking below minimum type size.
      var readableWidth = longest * 22 / l.size;
      available = Math.min(W * (1 - 2*margin), Math.max(available,readableWidth));
      var size = Math.min(l.size, l.size * available / Math.max(1,longest));
      var leading = size * 1.18;
      var pad = size * (l.family === 'serif' && l.width_scale < 0.85 ? 0.49 : 0.61) +
        4 + l.stroke_px + leading*(rows.length-1)/2;
      // The browser's fallback font can extend past the nominal em box.
      var edgePad = Math.max(pad, size*0.8 + leading*(rows.length-1)/2 + l.stroke_px);
      var y = Math.max(edgePad, Math.min(H-edgePad,l.y*H));
      var candidates = [y];
      occupied.forEach(function(b) { candidates.push(b[0]-pad,b[1]+pad); });
      y = candidates.sort(function(a,b){return Math.abs(a-y)-Math.abs(b-y);}).find(function(v){
        return v>=edgePad && v<=H-edgePad && occupied.every(function(b){return v+pad<=b[0] || v-pad>=b[1];});
      });
      if (y == null) return;
      occupied.push([y-pad,y+pad]);
      var x = W * (l.align === 'center' ? 0.5 : l.align === 'left' ? margin : 1-margin);
      var align = l.align === 'center' ? 'middle' : l.align === 'left' ? 'start' : 'end';
      rows.forEach(function(content,i) {
        var baseline = y + (i-(rows.length-1)/2)*leading;
        parts.push('<text data-slot="'+l.role+'" x="'+x+'" y="'+baseline+'" dominant-baseline="central" text-anchor="'+align+
        '" stroke="#FFFFFF" stroke-width="'+(2*l.stroke_px*size/l.size)+'" paint-order="stroke" stroke-linejoin="round"'+
        ' transform="translate('+x+' 0) scale('+l.width_scale+' 1) translate('+(-x)+' 0)"'+
        ' font-style="'+slant+'" letter-spacing="'+(l.track_em*size)+'" font-size="'+size+'" font-weight="'+l.weight+'" font-family="'+family+'" fill="'+l.color+'">'+esc(content)+'</text>');
      });
    });
"""
