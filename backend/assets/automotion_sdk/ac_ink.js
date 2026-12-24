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
    if(k*size<33) throw Error('unreadable typography');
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
  function cardLabel(label,x,y,w,h,r) {
    const size=min(h*.48,tall?104:109), limit=w*.9;
    g.font='600 '+size+'px "'+display+'", "SC", sans-serif';
    const measure=s=>g.measureText(s).width;
    if(measure(label)*33<=limit*size){
      type(label,x,y,size,limit,display,ink,r);
      return;
    }
    // Balance two whole-word lines between the rules. The same 33px
    // readability floor still applies to each line separately.
    const words=label.split(/\s+/);
    let lines, best=Infinity;
    for(let i=1;i<words.length;i++){
      const pair=[words.slice(0,i).join(' '),words.slice(i).join(' ')];
      const widest=max(...pair.map(measure));
      if(widest<best){best=widest;lines=pair;}
    }
    if(!lines)throw Error('unreadable typography');
    const fit=min(h*.26,size,limit*size/best);
    lines.forEach((line,i)=>type(line,x,y+(i-.5)*fit*1.15,fit,limit,display,ink,r));
  }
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
      cardLabel(beats[i].label,cx,cy+lift,w,bh,r);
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
