// Trusted offline compositor. Input is data, never markup or code. Frame times
// are absolute so skipping frames and seeking backward produce identical pixels.
window.inkFilm = async ({scene, onsets, width, height, theme}) => {
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const g = canvas.getContext('2d', {alpha:false});
  const {paper, foil, ink, display, body} = theme;
  const {kind, beats, emphasis, curvature} = scene;
  const horizontal = scene.axis === 'horizontal';
  const n = beats.length, sign = scene.sweep === 'inward' ? -1 : 1;
  const W = 1920, H = W * height / width, TAU = Math.PI * 2;
  const {cos, sin, pow, min, max, abs} = Math;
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
  // A single fold travelling through an engraved sheet. Two opposing strands
  // meet at the hinge. Density changes with the spoken hand-off, not a value.
  function compare(p, reveal) {
    const mid=H*.323, tension=smooth(reveal[1]), travel=sign*(1.5+p*3);
    const waist=(.47+curvature*.06)*(1-tension)+.5*tension;
    for(let j=0;j<132;j++){
      const v=j/131, phase=TAU*v, crest=cos(phase+travel);
      const l=sin(phase*2+travel)*.5+.5;
      stroke(ctx=>{
        for(let k=0;k<=150;k++) {
          const t=k/150,x=(t-waist)*TAU;
          const rad=sin(x*.88)*(.75+.25*cos(x*1.5+travel));
          const y=mid+H*(.154*rad*crest+.04*sin(phase+x*1.4+travel)
                    +curvature*.08*sin(x*1.8+p*3)+.048*sin(x+tension));
          ctx.lineTo(t*W,y);
        }
      },j%8===0?paper:foil,j%8===0?1.85:1,.16+.62*l*l);
    }
    g.save();g.translate(W*waist,mid);g.rotate((1-tension)*.24*sign);
    const len=H*.207*ease(p*5);
    stroke(c=>{c.moveTo(0,-len);c.lineTo(0,len)},paper,1.6,.8);
    g.fillStyle=paper;g.rotate(Math.PI/4);g.fillRect(-6,-6,12,12);g.restore();
  }
  // Split one bank of contours into a distinct etched volume per idea.
  function parts(p,reveal) {
    const seq=scene.relation==='sequence', y=H*.32;
    if(seq) stroke(c=>{c.moveTo(W*.17,y);c.lineTo(W*(.17+.66*ease(p*1.4)),y)},foil,2,.65);
    for(let i=0;i<n;i++){
      const r=ease(reveal[i]), center=W*(i+.5)/n;
      const x=sign===1?W/2+(center-W/2)*r:center+W*.06*(1-r);
      const R=min(H*.18,W*.202/n);
      g.save();g.translate(x,y);
      g.rotate((i%2?1:-1)*(.42+curvature+p*.6));
      for(let k=0;k<78;k++){
        const t=k/77, turn=(i+1)*.35+t*2.4+p*sign*1.7;
        const z=sin(turn), radius=R*(.68+.3*cos((t-.5)*Math.PI));
        const h=radius*(.15+.49*abs(z));
        stroke(c=>c.ellipse(0,(t-.5)*R*.91,radius,h,turn*.39,0,TAU),
          i===emphasis?foil:paper,k%9===0?2:1,
          (.1+.66*pow(abs(cos(turn*1.7)),3))*r);
      }
      g.restore();
    }
  }
  // A rotating iris resolves into a single unbroken figure. No fabricated
  // count-up, scale marks, or division between incomparable quantities.
  function metric(p,reveal){
    const single=scene.relation==='focus', y=H*.418;
    const shown=single?[emphasis]:beats.map((_,i)=>i);
    for(const i of shown){
      const x=single?W/2:W*(i+.5)/n, size=single?H*.36:H*.20;
      const a=sign*p*.85+curvature, r=ease(reveal[i]);
      g.save();g.translate(x,single?y:H*.315);
      for(let j=0;j<220;j++){
        const t=TAU*j/220, wave=sin(5*t+a*4);
        const angle=t+a, inner=size*(.61+.10*r+.05*wave), outer=size*(.9+.13*wave);
        stroke(c=>{
          c.moveTo(inner*cos(angle),inner*sin(angle));
          const b=angle+.2+curvature*.52+sign*.95*(1-r);
          c.lineTo(outer*cos(b),outer*sin(b));
        },j%11?foil:paper,j%11?1.65:3,.3+.6*pow(cos(t*2-a*4),2));
      }
      g.restore();
    }
  }
  return p => {
    g.setTransform(width/W,0,0,width/W,0,0);
    g.fillStyle=ink;g.fillRect(0,0,W,H);
    gradient(W*(.33+p*.26),H*.24,W*.56,foil+'21');
    gradient(W*.16,H*.86,W*.52,'#2a536332');
    const reveal=onsets.map(t=>clamp((p-t)*6.5));
    if(kind==='contrast')compare(p,reveal);
    if(kind==='process')parts(p,reveal);
    if(kind==='metric')metric(p,reveal);
    // Keep the lettering inside the iris quiet even when the inner
    // boundary turns across a long unit or a qualifier.
    if(scene.relation==='focus'){
      g.save();g.translate(W/2,H*.42);g.scale(1.7,1);
      const shade=g.createRadialGradient(0,0,H*.14,0,0,H*.33);
      shade.addColorStop(0,ink+'FA');shade.addColorStop(.65,ink+'DE');shade.addColorStop(1,ink+'00');
      g.fillStyle=shade;g.fillRect(-W/2,-H/2,W,H);g.restore();
    }
    g.drawImage(bg,0,0,W,H);
    const focus=scene.relation==='focus';
    for(let i=0;i<n;i++){
      const beat=beats[i], hi=i===emphasis, r=reveal[i];
      if(focus){
        if(!hi)type(beat.label,W/2,H*.26,48,W*.58,body,paper,r);
        else type(beat.label,W/2,H*.425,180,W*.54,display,paper,r);
        type(beat.detail,W/2,H*(hi?.59:.14),42,W*.67,body,foil,r);
      }else{
        const dock = smooth((p-onsets[1]+.17)/.24);
        const anchor = kind==='contrast' && i===0 ? .5-.25*dock : (i+.5)/n;
        const x=horizontal?W*anchor:W*.5;
        const y=horizontal?H*.657:H*(.555+.245*(i+.5)/n);
        if(horizontal){
          type(beat.label,x,y,hi?116:99,W*.85/n,display,hi?paper:foil,r);
          type(beat.detail,x,y+H*.097,42,W*.86/n,body,paper,r);
        }else{
          type(beat.label+(beat.detail?'   /   '+beat.detail:''),x,y,68,W*.86,body,hi?paper:foil,r);
        }
      }
    }
    return canvas.toDataURL('image/jpeg',.964).split(',')[1];
  };
};
