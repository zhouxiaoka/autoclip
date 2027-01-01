// Trusted offline compositor. Input is data, never markup or code. Frame times
// are absolute so skipping frames and seeking backward produce identical pixels.
window.inkFilm = async ({scene, onsets, width, height, theme, thread="", preview=false}) => {
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const g = canvas.getContext('2d', {alpha:false});
  const {paper, foil, ink, body} = theme;
  // Use the host's upright face for explanatory text, including serif kits.
  const display = theme.display==='Instrument Serif' ? body : theme.display;
  const {kind, beats, emphasis} = scene;
  const n = beats.length, W = width, H = height;
  const {cos, sin, min, max} = Math;
  const clamp = x => min(1, max(0, x));
  const smooth = x => clamp(x)**2 * (3-2*clamp(x));
  const ease = x => 1-(1-clamp(x))**4;
  for (const family of new Set([display,body])) {
    if (!(await document.fonts.load('600 64px "'+family+'"','Aa')).length) throw Error('missing font');
  }
  await document.fonts.load('48px SC','中');
  function stroke(points,color,size,opacity) {
    g.beginPath(); points(g); g.strokeStyle=color; g.lineWidth=size;
    g.globalAlpha=clamp(opacity); g.stroke(); g.globalAlpha=1;
  }
  function type(str,x,y,size,limit,font,color,appear) {
    if(!str || appear<=0) return;
    g.save();
    g.font='600 '+size+'px "'+font+'", "SC", sans-serif';
    const k=min(1,limit/max(1,g.measureText(str).width));
    if(k*size<33){
      // Balance two whole-word lines inside the existing label area.
      // Measure in the same font and retain the floor on both lines.
      const words=str.split(/\s+/);
      let lines, best=Infinity;
      for(let i=1;i<words.length;i++){
        const pair=[words.slice(0,i).join(' '),words.slice(i).join(' ')];
        const widest=max(...pair.map(s=>g.measureText(s).width));
        if(widest<best){best=widest;lines=pair;}
      }
      g.restore();
      const fit=min(size*.54,limit*size/best);
      if(!lines||fit<33)throw Error('unreadable typography');
      lines.forEach((line,i)=>type(line,x,y+(i-.5)*fit*1.15,fit,limit,font,color,appear));
      return;
    }
    g.translate(x,y); g.scale(k,k); g.textAlign='center'; g.textBaseline='middle';
    g.beginPath(); g.rect(-limit/k/2,-size*.76,limit/k,size*1.56); g.clip();
    g.fillStyle=color;
    g.fillText(str,0,size*.16*(1-ease(appear)));
    g.restore();
  }
  // This is also the geometric contract reported to the host. The remaining
  // canvas stays a plain field for the independent caption pass.
  const tall=H>W, margin=W*(theme.side??.065);
  const left=margin, right=W-margin, top=H*(theme.top??.05);
  const B=H*(theme.limit??(tall?.74:.84)), span=B-top, mid=top+span/2;
  const X=right-left;
  function line(x,y,u,v,color=foil,a=1,w=2){
    stroke(c=>{c.moveTo(x,y);c.lineTo(u,v)},color,w,a);
  }
  function panel(x,y,w,h,color,alpha=1){
    g.save();g.fillStyle=color;g.globalAlpha=alpha;g.fillRect(x,y,w,h);g.restore();
  }
  function arrow(x,y,ex,ey,alpha){
    const a=Math.atan2(ey-y,ex-x);
    line(x,y,ex,ey,foil,alpha,4);
    for(const d of [-1,1])line(ex,ey,ex-25*cos(a+d*.64),ey-25*sin(a+d*.64),foil,alpha,4);
  }
  // Older saved plans may have a topic-only introduction. Never imply
  // unspoken counts or future values with an unlabeled diagram.
  function lead(p){
    type(thread,W/2,mid,min(span*.26,176),X*.92,display,paper,p*4+.12);
  }
  // Keep corresponding values in the same reading order on both canvases.
  // Neither the random sampling of design fields nor browser time changes it.
  g.font='600 58px "'+display+'", "SC", sans-serif';
  const stack=tall||beats.some(b=>g.measureText(b.label).width>X/n*.78);
  function unfold(p,reveal){
    const seq=scene.relation==='sequence';
    const a=top+span*(thread?.19:.04), area=B-a;
    const width=stack?X:X/n,h=stack?area/n:area;
    if(thread)type(thread,W/2,top+.074*span,tall?70:58,X*.92,display,foil,1);
    const contrast=kind==='contrast', center=a+area*.5;
    const dock=contrast?smooth((p-onsets[1]+.15)/.15):0;
    // A contrasting field unfolds with the second claim. It starts
    // behind the entire label so its contrast holds even at the onset.
    if(contrast&&reveal[1]>0){
      const inset=(1-ease(reveal[1]))*.04;
      panel(left+(stack?0:width)+width*inset,a+(stack?h:0)+h*inset,
            width*(1-2*inset),h*(1-2*inset),foil);
    }
    for(let i=0;i<n;i++){
      const r=ease(reveal[i]), hi=i===emphasis;
      const x=left+(stack?0:i*width), y=a+(stack?i*h:0);
      const color=hi?foil:paper;
      if(contrast){
        const move=(i?1:-1)*.5*dock;
        const cx=W/2+(stack?0:move*width), cy=center+(stack?move*h:0);
        type(beats[i].label,cx,cy,min(h*.38,tall?148:160),width*.86,display,i?ink:paper,r);
        continue;
      }
      // Each leaf carries its own spoken label. Never paint an empty
      // future slot or generate an index independent of its content.
      if(!r)continue;
      const cx=x+width/2,cy=y+h/2;
      const w=width*(stack?.90:.87), bh=min(h*.72,w*.77);
      if(seq&&i){
        const d=(stack?h-bh:width-w)*.32;
        if(stack)arrow(cx,y-d,cx,y+d,r);
        else arrow(x-d,cy,x+d,cy,r);
      }
      const lift=(1-r)*bh*.12;
      panel(cx-w/2,cy-bh/2+lift,w,bh,color);
      const edge=w*.4*r;
      for(const side of [-1,1]){
        const rule=cy+lift+side*bh*.36;
        line(cx-edge,rule,cx+edge,rule,ink,.55*r,1.5);
      }
      type(beats[i].label,cx,cy+lift,min(bh*.48,tall?104:109),w*.9,display,ink,r);
    }
  }
  function focus(reveal){
    if(thread)type(thread,W/2,top+.07*span,tall?76:50,X*.89,display,paper,1);
    const pair=scene.relation==='pair';
    if(pair){
      for(let i=0;i<2;i++){
        const x=stack?W/2:left+X*(i+.5)/2;
        const y=stack?mid+(i-.5)*span*.40:mid;
        type(beats[i].label,x,y,span*(stack?.22:.34),X*(stack?.9:.43),
             display,i===emphasis?foil:paper,reveal[i]);
      }
    }else{
      if(emphasis)type(beats[0].label,W/2,mid-span*.19,span*.11,X*.91,body,foil,reveal[0]);
      type(beats[emphasis].label,W/2,mid+(emphasis?span*.10:0),
           span*.32,X*.91,display,paper,reveal[emphasis]);
    }
  }
  return p => {
    g.fillStyle=ink;g.fillRect(0,0,W,H);
    g.save();g.beginPath();g.rect(left,top,X,span);g.clip();
    const reveal=onsets.map((t,i)=>clamp((p-t)*6.5+(i===0&&t===0 ? .09 : 0)));
    if(preview)lead(p);
    else if(kind==='metric')focus(reveal);
    else unfold(p,reveal);
    g.restore();
    return canvas.toDataURL('image/jpeg',.964).split(',')[1];
  };
};

// Mode 2: Transparent in-frame overlay compositor.
// Paints ONLY inside the solved safe `box` ({x, y, w, h} normalized 0..1) on an RGBA
// transparent canvas so the live speaker and native captions stay 100% continuous.
window.inkOverlay = async ({scene, onsets, width, height, theme, box, thread="", preview=false}) => {
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const g = canvas.getContext('2d', {alpha:true});
  const {paper, foil, ink, body} = theme;
  const display = theme.display==='Instrument Serif' ? body : theme.display;
  const {kind, beats, emphasis} = scene;
  const n = beats.length, W = width, H = height;
  const {min, max} = Math;
  const clamp = x => min(1, max(0, x));
  const ease = x => 1-(1-clamp(x))**4;

  for (const family of new Set([display, body])) {
    if (!(await document.fonts.load('600 64px "'+family+'"','Aa')).length) throw Error('missing font');
  }
  await document.fonts.load('48px SC','中');

  function hexToRgba(hex, a) {
    const h = String(hex || '#171316').replace('#','');
    const pr = parseInt(h.slice(0,2),16);
    const pg = parseInt(h.slice(2,4),16);
    const pb = parseInt(h.slice(4,6),16);
    const r = Number.isNaN(pr) ? 23 : pr;
    const gr = Number.isNaN(pg) ? 19 : pg;
    const b = Number.isNaN(pb) ? 22 : pb;
    return `rgba(${r},${gr},${b},${a})`;
  }

  function roundRectPath(x, y, w, h, rad) {
    const r = min(rad, w/2, h/2);
    g.beginPath();
    g.moveTo(x+r, y);
    g.arcTo(x+w, y, x+w, y+h, r);
    g.arcTo(x+w, y+h, x, y+h, r);
    g.arcTo(x, y+h, x, y, r);
    g.arcTo(x, y, x+w, y, r);
    g.closePath();
  }

  function fitText(str, cx, cy, maxSize, maxW, font, color, appear, align='center') {
    if (!str || appear <= 0) return;
    g.save();
    g.globalAlpha *= clamp(appear);
    g.font = '700 ' + Math.round(maxSize) + 'px "' + font + '", "SC", sans-serif';
    const measured = max(1, g.measureText(str).width);
    const k = min(1, maxW / measured);
    g.translate(cx, cy + (1 - ease(appear)) * maxSize * 0.14);
    g.scale(k, k);
    g.textAlign = align;
    g.textBaseline = 'middle';
    g.fillStyle = color;
    g.fillText(str, 0, 0);
    g.restore();
  }

  const bx = (box?.x ?? 0.06) * W;
  const by = (box?.y ?? 0.06) * H;
  const bw = (box?.w ?? 0.88) * W;
  const bh = (box?.h ?? 0.24) * H;
  const padX = max(24, bw * 0.055);
  const padY = max(18, bh * 0.10);
  const ix = bx + padX + 10;
  const iy = by + padY;
  const iw = max(40, bw - padX * 2 - 10);
  const ih = max(40, bh - padY * 2);
  const wideCard = bw / max(1, bh) >= 1.55;

  return p => {
    g.clearRect(0, 0, W, H);
    const enter = ease(clamp(p / 0.12));
    const exit = p > 0.88 ? ease(clamp((1 - p) / 0.12)) : 1;
    const alpha = enter * exit;
    if (alpha <= 0.005) {
      return canvas.toDataURL('image/png').split(',')[1];
    }
    const liftY = (1 - enter) * 16;

    g.save();
    g.globalAlpha = alpha;

    // 1. Elevated translucent card inside safe `box`
    const rad = min(22, bh * 0.12);
    g.save();
    g.shadowColor = 'rgba(0,0,0,0.44)';
    g.shadowBlur = 26;
    g.shadowOffsetY = 8;
    roundRectPath(bx, by + liftY, bw, bh, rad);
    g.fillStyle = hexToRgba(ink, 0.88);
    g.fill();
    g.restore();

    roundRectPath(bx, by + liftY, bw, bh, rad);
    g.strokeStyle = hexToRgba(foil, 0.55);
    g.lineWidth = 2;
    g.stroke();

    // Accent left bar
    const barH = max(20, (bh - padY * 1.4) * enter);
    roundRectPath(bx + 12, by + liftY + (bh - barH) / 2, 6, barH, 3);
    g.fillStyle = foil;
    g.fill();

    // 2. Clip inner content strictly to card
    g.save();
    roundRectPath(bx, by + liftY, bw, bh, rad);
    g.clip();

    const reveal = onsets.map((t, i) => clamp((p - t) * 7.0 + (i === 0 && t === 0 ? 0.15 : 0)));
    const contentTop = iy + liftY;

    if (preview && thread) {
      fitText(thread, ix + iw / 2, contentTop + ih / 2, min(ih * 0.42, 72), iw * 0.94, display, paper, enter);
    } else if (kind === 'metric') {
      if (n === 1) {
        fitText(beats[0].label, ix + iw / 2, contentTop + ih / 2, min(ih * 0.56, 108), iw * 0.94, display, foil, reveal[0]);
      } else if (scene.relation === 'pair' && wideCard) {
        for (let i = 0; i < 2; i++) {
          const cx = ix + iw * (i + 0.5) / 2;
          fitText(beats[i].label, cx, contentTop + ih / 2, min(ih * 0.46, 86), iw * 0.44, display, i === emphasis ? foil : paper, reveal[i]);
        }
        g.strokeStyle = hexToRgba(foil, 0.35);
        g.lineWidth = 2;
        g.beginPath();
        g.moveTo(ix + iw / 2, contentTop + ih * 0.2);
        g.lineTo(ix + iw / 2, contentTop + ih * 0.8);
        g.stroke();
      } else {
        const subIdx = emphasis === 0 ? 1 : 0;
        fitText(beats[subIdx].label, ix + iw / 2, contentTop + ih * 0.28, min(ih * 0.24, 42), iw * 0.92, body, paper, reveal[subIdx]);
        fitText(beats[emphasis].label, ix + iw / 2, contentTop + ih * 0.68, min(ih * 0.42, 88), iw * 0.94, display, foil, reveal[emphasis]);
      }
    } else if (kind === 'contrast') {
      for (let i = 0; i < min(2, n); i++) {
        const r = reveal[i];
        if (r <= 0) continue;
        if (wideCard) {
          const colW = (iw - 16) / 2;
          const cx = ix + i * (colW + 16);
          roundRectPath(cx, contentTop + 4, colW, ih - 8, 12);
          g.fillStyle = i === 1 ? hexToRgba(foil, 0.92 * r) : hexToRgba(paper, 0.10 * r);
          g.fill();
          fitText(beats[i].label, cx + colW / 2, contentTop + ih / 2, min(ih * 0.38, 66), colW * 0.88, display, i === 1 ? ink : paper, r);
        } else {
          const rowH = (ih - 12) / 2;
          const ry = contentTop + i * (rowH + 12);
          roundRectPath(ix, ry, iw, rowH, 12);
          g.fillStyle = i === 1 ? hexToRgba(foil, 0.92 * r) : hexToRgba(paper, 0.10 * r);
          g.fill();
          fitText(beats[i].label, ix + iw / 2, ry + rowH / 2, min(rowH * 0.48, 62), iw * 0.88, display, i === 1 ? ink : paper, r);
        }
      }
    } else {
      // process (sequence / parts)
      const seq = scene.relation === 'sequence';
      if (wideCard) {
        const gap = seq ? 26 : 12;
        const slotW = (iw - gap * (n - 1)) / n;
        for (let i = 0; i < n; i++) {
          const r = reveal[i];
          if (r <= 0) continue;
          const sx = ix + i * (slotW + gap);
          roundRectPath(sx, contentTop + 6, slotW, ih - 12, 12);
          g.fillStyle = i === emphasis ? hexToRgba(foil, 0.92 * r) : hexToRgba(paper, 0.12 * r);
          g.fill();
          fitText(beats[i].label, sx + slotW / 2, contentTop + ih / 2, min(ih * 0.34, 54), slotW * 0.88, display, i === emphasis ? ink : paper, r);
          if (seq && i > 0) {
            g.strokeStyle = hexToRgba(foil, 0.8 * r);
            g.lineWidth = 3;
            g.beginPath();
            g.moveTo(sx - gap + 5, contentTop + ih / 2);
            g.lineTo(sx - 5, contentTop + ih / 2);
            g.stroke();
          }
        }
      } else {
        const gap = 10;
        const slotH = (ih - gap * (n - 1)) / n;
        for (let i = 0; i < n; i++) {
          const r = reveal[i];
          if (r <= 0) continue;
          const sy = contentTop + i * (slotH + gap);
          roundRectPath(ix, sy, iw, slotH, 10);
          g.fillStyle = i === emphasis ? hexToRgba(foil, 0.92 * r) : hexToRgba(paper, 0.12 * r);
          g.fill();
          fitText(beats[i].label, ix + iw / 2, sy + slotH / 2, min(slotH * 0.50, 48), iw * 0.90, display, i === emphasis ? ink : paper, r);
        }
      }
    }

    g.restore();
    g.restore();
    return canvas.toDataURL('image/png').split(',')[1];
  };
};
