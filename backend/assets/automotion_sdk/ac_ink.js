// Trusted offline compositor. Input is data, never markup or code. Frame times
// are absolute so skipping frames and seeking backward produce identical pixels.
window.inkFilm = async ({scene, onsets, width, height, theme, thread="", preview=false, count=0}) => {
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const g = canvas.getContext('2d', {alpha:false});
  const {paper, foil, ink, display, body} = theme;
  const {kind, beats, emphasis, curvature} = scene;
  const horizontal = scene.axis === 'horizontal';
  const n = beats.length, sign = scene.sweep === 'inward' ? -1 : 1;
  const W = width, H = height, TAU = Math.PI * 2;
  const {cos, sin, pow, min, max} = Math;
  const clamp = x => min(1, max(0, x));
  const smooth = x => clamp(x)**2 * (3-2*clamp(x));
  const ease = x => 1-(1-clamp(x))**4;
  const gradient = (x,y,r,c) => {
    const f = g.createRadialGradient(x,y,0,x,y,r);
    f.addColorStop(0,c); f.addColorStop(1,c.slice(0,7)+'00');
    g.fillStyle=f; g.fillRect(0,0,W,H);
  };
  for (const family of [display,body]) {
    if (!(await document.fonts.load('64px "'+family+'"','Aa')).length) throw Error('missing font');
  }
  await document.fonts.load('48px SC','中');
  // A stable, subpixel paper grain. No Math.random or browser clock.
  const bg = document.createElement('canvas'); bg.width=width; bg.height=height;
  const gc=bg.getContext('2d'), pixels=gc.createImageData(width,height);
  let seed=4149;
  for(let j=0;j<pixels.data.length;j+=4){
    seed=(Math.imul(seed,1664525)+1013904223)>>>0;
    pixels.data[j]=pixels.data[j+1]=pixels.data[j+2]=seed>>>24;
    pixels.data[j+3]=13;
  }
  gc.putImageData(pixels,0,0);
  function stroke(points,color,size,opacity) {
    g.beginPath(); points(g); g.strokeStyle=color; g.lineWidth=size;
    g.globalAlpha=clamp(opacity); g.stroke(); g.globalAlpha=1;
  }
  function type(str,x,y,size,limit,font,color,appear) {
    if(!str || appear<=0) return;
    g.save();
    g.font=size+'px "'+font+'", "SC", sans-serif';
    const k=min(1,limit/max(1,g.measureText(str).width));
    if(k*size<33) throw Error('unreadable typography');
    g.translate(x,y); g.scale(k,k); g.textAlign='center'; g.textBaseline='middle';
    g.beginPath(); g.rect(-limit/k/2,-size*.76,limit/k,size*1.56); g.clip();
    g.fillStyle=color;g.globalAlpha=ease(appear);
    g.fillText(str,0,size*.91*(1-ease(appear)));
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
  // Split a single engraved disk on the same axis as the comparison.
  function split(x,y,r,spread,vertical,phase){
    g.save();g.translate(x,y);if(vertical)g.rotate(TAU/4);
    for(let j=0;j<2;j++){
      const d=j?1:-1;
      g.save();g.translate(d*r*.23*spread,0);g.scale(d,1);
      g.beginPath();g.arc(0,0,r,-TAU/4,TAU/4);g.closePath();g.clip();
      panel(0,-r,r,2*r,j?foil:paper);
      g.translate(.3*r,0);g.rotate(d*(curvature+phase*.42));
      for(let i=-75;i<=75;i++){
        const f=i/75;
        line(f*2*r,-2*r,f*2*r,2*r,ink,.82,r*(.002+.024*pow(.5+.5*sin(f*4+phase+d),2)));
      }
      g.restore();
    }
    g.restore();
  }
  function arrow(x,y,ex,ey,alpha){
    const a=Math.atan2(ey-y,ex-x);
    line(x,y,ex,ey,foil,alpha,4);
    for(const d of [-1,1])line(ex,ey,ex-25*cos(a+d*.64),ey-25*sin(a+d*.64),foil,alpha,4);
  }
  // Unlabelled aperture. No implied denominator, progress or baseline.
  function dial(x,y,r,p){
    const a=sign*(.28*p+.15*curvature);
    for(let j=0;j<180;j++){
      const q=TAU*j/180+a, t=.5+.5*cos(3*q+p*3);
      const l=r*(.79-.13*t-(j%9===0?.06:0));
      line(x+l*cos(q),y+l*sin(q),x+r*cos(q),y+r*sin(q),j%9?foil:paper,.28+.7*t,j%9?2:4);
    }
  }
  function lead(p){
    const k=ease(p*3.2), drift=smooth(p);
    const x=tall?W/2:left+.735*X, y=tall?top+.34*span:mid;
    const s=min(X*(tall?.68:.395),span*(tall?.463:.65))*(.82+.18*k+.052*drift);
    if(kind==='process'&&scene.relation==='sequence'){
      for(let j=0;j<24;j++){
        const t=j/23,offset=s*(t-.5)*(.41+.31*k);
        const u=sin(p*6-t*3)*s*.04;
        const tip=x+offset+u, d=s*(.205+.15*sin(t*Math.PI));
        stroke(c=>{c.moveTo(tip-d*.55,y-d);c.lineTo(tip,y);c.lineTo(tip-d*.55,y+d)},
               j%6===0?paper:foil,4+4*t,.23+.77*pow(sin(p*4-t*2),2));
      }
    }else if(kind==='process'){
      // Preview the structure, never a numbered list of unspoken points.
      for(let j=0;j<count;j++){
        const d=(j/(count-1)-.5)*s*(.09+.46*k+.07*drift);
        const r=s*.51;
        for(let z=0;z<18;z++){
          g.beginPath();g.ellipse(x,y+d-z*1.6,r,r*(.2+.09*drift),-.16,0,TAU);
          g.fillStyle=z===17?(j?foil:paper):ink;g.fill();
          g.strokeStyle=j?foil:paper;g.lineWidth=.6;g.stroke();
        }
        for(let f=1;f<12;f++)stroke(c=>c.ellipse(x,y+d-27,r*f/12,r*(.2+.09*drift)*f/12,-.16,0,TAU),ink,1.5,.5);
      }
    }else if(kind==='contrast')split(x,y,s*.47,k,!horizontal||tall,p);
    else {
      dial(x,y,s*.55,p);
      for(let j=0;j<3;j++){
        const r=s*(.17+.1*j+.038*sin(p*5+j));
        stroke(c=>c.ellipse(x,y,r,r*(.44+.42*k),p+j,0,TAU),paper,2,.78);
      }
    }
    const tx=tall?W/2:left+X*.23, ty=tall?top+.782*span:mid;
    const w=X*(tall?.96:.46);
    line(tx-w*k/2,ty-span*.151,tx+w*k/2,ty-span*.151,foil,.8);
    type(thread,tx,ty,tall?169:178,w,display,paper,p*6+.32);
    line(tx-w*k/2,ty+span*.151,tx+w*k/2,ty+span*.151,foil,.8);
  }
  function unfold(p,reveal){
    // Stack long labels rather than compressing them below the reading floor.
    g.font='58px "'+display+'", "SC", sans-serif';
    const stack=tall||!horizontal||(kind==='process'&&
      beats.some(b=>g.measureText(b.label).width>X/n*.78));
    const seq=scene.relation==='sequence';
    const a=top+span*(thread?.19:.04), area=B-a;
    const width=stack?X:X/n,h=stack?area/n:area;
    if(thread)type(thread,W/2,top+.074*span,tall?70:58,X*.92,display,foil,1);
    const contrast=kind==='contrast', dock=smooth((p-onsets[1]+.10)/.28);
    const center=a+area*.5;
    if(contrast){
      const half=stack?h:width;
      const turn=scene.sweep==='inward';
      const len=(.5+.5*dock)*half;
      if(stack)panel(left,turn?center-len:center,X,len,foil,.09);
      else panel(turn?W/2-len:W/2,a,len,area,foil,.09);
      split(W/2,center,min(half*.126,120),dock,stack,p);
    }
    for(let i=0;i<n;i++){
      const r=ease(reveal[i]), hi=i===emphasis;
      const x=left+(stack?0:i*width), y=a+(stack?i*h:0);
      const color=hi?foil:paper;
      if(contrast){
        const move=(i?1:-1)*(.55+.03*dock);
        const cx=W/2+(stack?0:move*width), cy=center+(stack?move*h:0);
        type(beats[i].label,cx,cy,min(h*.38,tall?127:144),width*(stack?.91:.74),display,color,r);
        const len=(stack?.31:.29)*width*r;
        line(cx-len,cy+min(108,h*.23),cx+len,cy+min(108,h*.23),color,.77,2);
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
      const lift=sign*(1-r)*bh*.12;
      panel(cx-w/2,cy-bh/2+lift,w,bh,color,r);
      const edge=w*.4*r;
      for(const side of [-1,1]){
        const rule=cy+lift+side*bh*.36;
        line(cx-edge,rule,cx+edge,rule,ink,.55*r,1.5);
      }
      type(beats[i].label,cx,cy+lift,min(bh*.48,tall?104:109),w*.9,display,ink,r);
    }
  }
  function focus(p,reveal){
    const y=top+span*.50;
    if(thread)type(thread,W/2,top+.065*span,tall?76:50,X*.89,display,paper,1);
    for(const i of scene.relation==='focus'?[emphasis]:beats.map((_,i)=>i)){
      const pair=scene.relation==='pair',stack=pair&&(tall||!horizontal);
      const x=pair&&!stack?left+X*(i+.5)/2:W/2;
      const cy=stack?y+(i-.5)*span*.45:y;
      const r=min(X*(pair&&!stack?.225:.47),span*(stack?.20:.39));
      dial(x,cy,r,p);
      g.save();g.translate(x,cy);g.scale(1.36,1);
      const mask=g.createRadialGradient(0,0,r*.58,0,0,r*.72);
      mask.addColorStop(0,ink);mask.addColorStop(1,ink+'00');
      g.fillStyle=mask;g.fillRect(-r,-r,2*r,2*r);g.restore();
      if(!pair&&i)type(beats[0].label,x,cy-r*.43,r*.18,r*1.25,body,foil,reveal[0]);
      type(beats[i].label,x,cy,r*.47,r*1.55,display,paper,reveal[i]);
    }
  }
  return p => {
    g.fillStyle=ink;g.fillRect(0,0,W,H);
    gradient(W*.37,mid,W*.68,foil+"14");
    g.save();g.beginPath();g.rect(left,top,X,span);g.clip();
    const reveal=onsets.map(t=>clamp((p-t)*6.5));
    if(preview)lead(p);
    else if(kind==='metric')focus(p,reveal);
    else unfold(p,reveal);
    g.restore();
    g.drawImage(bg,0,0,W,H);
    return canvas.toDataURL('image/jpeg',.964).split(',')[1];
  };
};
