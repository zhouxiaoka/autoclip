// Atlas • edition II. All state, including shutter trails, is a function of frame number.
(() => {
  "use strict";
  const canvas = document.querySelector("canvas");
  const spatial=window.createAtlasSubject?.(window.AtlasSpatial,canvas,scene.design);
  if(scene.design&&!spatial)throw Error("Assembly needs WebGL 2");
  window.atlasRenderer=spatial?"webgl2":"canvas2d";
  const c = canvas.getContext("2d", {alpha:false});
  const {floor, min, max, PI, sin, cos, pow, sqrt, abs, exp, atan2} = Math;
  const tau = PI * 2;
  const white = "#fff6df", mint = "#88e6dd", gold = "#ffb568";
  const clamp = t => min(1,max(0,t));
  const ease = f => {const t=clamp(f); return t*t*(3-2*t);};
  const mix = (a,b,f) => a+(b-a)*f;
  const idx = scene.side === "right" ? 1 : 0;
  const hero = scene.boxes[idx], type = scene.boxes[1-idx];
  const center = hero.x+hero.w/2;
  function stops(g,cs) {
    cs.forEach((s,i)=>g.addColorStop(i/(cs.length-1),s));
    return g;
  }
  const gradient = (x,y,X,Y,...cs) => stops(c.createLinearGradient(x,y,X,Y),cs);
  function disk(x,y,r,color) {
    c.fillStyle=color;c.beginPath();c.arc(x,y,r,0,tau);c.fill();
  }
  function bloom(x,y,r,col,opacity=1) {
    c.save();c.globalAlpha*=opacity;
    disk(x,y,r,stops(c.createRadialGradient(x,y,0,x,y,r),[col,col+"30",col+"09",col+"00"]));
    c.restore();
  }
  function line(x,y,X,Y,color,w=1) {
    c.beginPath();c.moveTo(x,y);c.lineTo(X,Y);c.lineWidth=w;c.strokeStyle=color;c.stroke();
  }
  function ring(x,y,r,color,w=1,a=0,b=tau) {
    c.beginPath();c.arc(x,y,r,a,b);c.lineWidth=w;c.strokeStyle=color;c.stroke();
  }
  function text(s,x,y,size,color,font="Arial",align="left",limit=500) {
    c.font=size+"px "+font;c.fillStyle=color;c.textAlign=align;c.fillText(s,x,y,limit);
  }
  function masked(box,fn) {
    c.save();c.beginPath();c.rect(box.x,box.y,box.w,box.h);c.clip();fn();c.restore();
  }

  // Baked relief, lit with a grazing key. No textures or external resources.
  let seed=3777;
  const rand=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/4294967296);
  const noiseTable=Float32Array.from({length:65536},rand);
  const at=(x,y)=>noiseTable[((y&255)<<8)+(x&255)];
  function noise(x,y) {
    const a=floor(x), b=floor(y), u=ease(x-a), v=ease(y-b);
    return mix(mix(at(a,b),at(a+1,b),u),mix(at(a,b+1),at(a+1,b+1),u),v);
  }
  function fbm(x,y) {
    let v=0;
    for(let i=0,a=.54;i<6;i++,a*=.48){
      v+=a*noise(x,y);
      const f=1.67*x+1.22*y;
      y=-1.22*x+1.67*y;x=f;
    }
    return v;
  }
  function texture(w,h,paint) {
    const tile=document.createElement("canvas");tile.width=w;tile.height=h;
    const ctx=tile.getContext("2d"),img=ctx.createImageData(w,h);
    for(let y=0,i=0;y<h;y++)for(let x=0;x<w;x++,i+=4)paint(img.data,i,x/w,y/h);
    ctx.putImageData(img,0,0);return tile;
  }
  const sky=texture(1536,864,(data,i,x,y)=>{
    const u=idx?x:1-x;
    const n=fbm(u*4,y*5+u*2);
    const light=exp(-((u-.79)**2*7+(y-.34)**2*6));
    let red=3+12*n,green=11+20*n,blue=18+27*n;
    if(scene.topic==="flow"){
      const horizon=.61-.085*u, dy=y-horizon;
      const glow=exp(-abs(dy)*7)*(.06+.94*u*u);
      const depth=1/(.09+abs(dy));
      const clouds=fbm(7*u,depth+2*n);
      const haze=(clouds-.48)*max(0,1-abs(dy))*90;
      red+=glow*187+haze+light*12;
      green+=glow*112+haze+light*53;
      blue+=glow*60+haze+light*76;
      if(dy>0){
        const ridge=fbm(20*u,dy*7);
        const shadow=ease((dy-.13+ridge*.19)*18);
        red*=1-.7*shadow;green*=1-.43*shadow;blue*=1-.22*shadow;
      }
    }else{
      const dust=pow(max(0,n-.22),3)*270*light;
      const bands=scene.topic==="optics"?sin(65*(x*x+y*.7+n*.04))*6*light:0;
      green+=light*39+dust+bands;blue+=light*41+dust+bands;
      red+=dust*.4+(scene.topic==="seismic"?light*39:0);
    }
    // A distant limb or interference fringes tie the two foreground planes
    // together. This field is decorative and carries no labels or evidence.
    if(scene.topic==="seismic"||scene.topic==="orbit"){
      const limb=.68-.14*u+.62*(u-.70)**2;
      const height=y-limb;
      const air=exp(-abs(height)*29)*(.28+u*.72);
      const sun=exp(-abs(height)*44-abs(u-.535)*18);
      if(height>=0){
        const stripe=fbm(25*u,sqrt(height)*9+2*n);
        const relief=pow(stripe,3)*exp(-height*14)*170;
        red=10+relief;green=21+relief*1.3;blue=32+relief*1.6;
      }
      red+=air*19+sun*234;green+=air*93+sun*190;blue+=air*150+sun*163;
    }else if(scene.topic==="optics"){
      const radius=sqrt((u-.87)**2+.40*(y-.48)**2);
      const specular=pow(.5+.5*cos(radius*radius*270),9);
      const flare=exp(-abs(radius-.391)*34);
      const glint=exp(-abs(y-.47)*11);
      const halo=(specular*31+flare*54)*ease(u*2.3)*(.4+.6*glint);
      red+=halo*1.23;green+=halo*.89;blue+=halo*.57;
    }
    if(scene.design){
      const studioLight=exp(-((u-.56)**2*4+(y-.41)**2*7));
      red=5+studioLight*18;green=9+studioLight*23;blue=16+studioLight*29;
    }
    const vignette=ease((1-y)*3)*(.46+.54*ease(u*1.55));
    const grain=(rand()-.5)*7;
    data[i]=red*vignette+grain;data[i+1]=green*vignette+grain;
    data[i+2]=blue*vignette+grain;data[i+3]=255;
  });
  const stars=Array.from({length:950},()=>[rand()*2080,rand()*1080,rand()]);
  function backdrop(time) {
    c.drawImage(sky,-42+23*sin(time*.25),-32+14*cos(time*.22),2010,1152);
    if(scene.topic==="flow"){
      for(let i=0;i<98;i++){
        const y=126+i*7;
        const x=(((time*105+i*787)%2490)-240);
        const length=40+i%13*17;
        line(x,y,x+length,y-length*.04,gradient(x,y,x+length,y,"#abe7ec00","#c8f3ff42","#abe7ec00"),1);
      }
    }else if(!scene.design){
      for(const [x,y,f] of stars){
        disk(x-time*3*f,y,1.4*f,"rgba(230,248,255,"+(.08+f*.49)+")");
      }
    }
  }

  function globe(kind) {
    return texture(800,800,(data,i,u,v)=>{
      const x=2*u-1,y=2*v-1,r=sqrt(x*x+y*y);
      if(r>1)return;
      const z=sqrt(1-r*r),a=atan2(y,x);
      const n=fbm(6*x+z,6*y+3*z);
      const clouds=fbm(x*11+3*n,y*16+z);
      const d=clamp(-x*.61-y*.67+z*.36);
      const rim=pow(1-z,3);
      const land=ease((n-.47)*14);
      let red=9+land*65,green=62+land*60,blue=99-land*26;
      if(kind==="earth"){
        const cloud=ease((clouds-.46)*9);
        red+=cloud*124;green+=cloud*111;blue+=cloud*98;
      }else if(kind==="rock"){
        red=175*n+67;green=130*n+52;blue=90*n+51;
      }else if(kind==="mars"){
        red=121+137*n;green=37+125*n;blue=21+94*n;
      }else if(kind==="venus"){
        red=216+60*clouds;green=116+109*clouds;blue=65+78*clouds;
      }else{
        const crust=ease((r-.927)*27);
        const grain=fbm(14*x,14*y);
        const t=r+.034*(n-.5)+.006*sin(a*11);
        const heat=exp(-t*t*4.1);
        const strata=.9+.085*sin(180*t+3*grain)+.13*sin(27*t);
        const core=ease((.49-t)*44);
        red=27+heat*222+core*64+52*grain;
        green=17+heat*88+core*71+41*grain;
        blue=25+heat*31+core*12+36*grain;
        const light=(.82+grain*.32)*strata;
        red=mix(red*light,15+land*61,crust);
        green=mix(green*light,78+land*101,crust);
        blue=mix(blue*light,90+land*95,crust);
      }
      const l=kind==="interior"?.9+.12*d:.05+.97*sqrt(d);
      const g=(rand()-.5)*10;
      data[i]=red*l+rim*72+g;data[i+1]=green*l+rim*162+g;
      data[i+2]=blue*l+rim*192+g;data[i+3]=255;
    });
  }
  const mantle=scene.topic==="seismic"?globe("interior"):null;
  const planets=scene.topic==="orbit"?["rock","venus","earth","mars"].map(globe):[];
  function pulse(x,y,t,col) {
    bloom(x,y,54,col,.7);disk(x,y,5,white);
    c.save();c.globalAlpha*=1-t%1;ring(x,y,8+t%1*31,col,2);c.restore();
  }
  function quake(view,t,u,prior,blend) {
    const R=240, a=-2.64, b=-.5;
    bloom(0,0,312,"#62b5bc",.6);
    c.drawImage(mantle,-R,-R,2*R,2*R);
    ring(0,0,R+1,mint,1.4);
    for(let i=0;i<120;i++){
      const angle=i*tau/120,r=R+9,h=i%10?4:13;
      line(r*cos(angle),r*sin(angle),(r+h)*cos(angle),(r+h)*sin(angle),"#dbede666",1.5);
    }
    function wave(surface,progress,color){
      const point=q=>surface?[(R+11*sin(q*PI))*cos(mix(a,b,q)),(R+11*sin(q*PI))*sin(mix(a,b,q))]:
        [R*mix(cos(a),cos(b),q),R*sin(a)+157*sin(PI*q)];
      for(let pass=0;pass<3;pass++){
        c.beginPath();
        for(let i=0;i<=100;i++)c.lineTo(...point(i*(pass?progress:1)/100));
        c.lineWidth=[1,16,5][pass];c.strokeStyle=color+["77","39","ff"][pass];c.stroke();
      }
      pulse(...point(progress),t,color);
    }
    const body=view==="body", outer=view==="surface";
    if(blend<1){
      c.save();c.globalAlpha=1-blend;
      if(prior!=="surface")wave(false,1,white);
      if(prior!=="body")wave(true,1,"#ffb249");
      c.restore();
    }
    if(!outer)wave(false,ease(u*1.65),white);
    if(!body)wave(true,ease(u*1.08),"#ffb249");
    pulse(R*cos(a),R*sin(a),t*.85,gold);
    if(view==="arrival"){
      ring(R*cos(b),R*sin(b),10,white,2);
      if(u>.58)text("FIRST",214,-172,22,white,"monospace","center");
    }
  }
  function orbit(view,t,u) {
    for(let i=0;i<4;i++){
      const y=-238+i*149, x=-130+22*sin(.63*t+i);
      const r=[35,60,65,45][i];
      c.drawImage(planets[i],x-r,y-r,2*r,2*r);
      line(x+r+12,y,5,y,"#bbddd999");
      if(view==="names"){
        c.save();c.globalAlpha=ease(5*u-i*.6);
        text(["Mercury","Venus","Earth","Mars"][i],19,y+12,38,white,"Georgia");c.restore();
      }
    }
  }
  function band(x,y,W,H,tint) {
    c.fillStyle=tint;c.fillRect(x,y,W,H);
  }
  const metal=(y,h)=>gradient(0,y,0,y+h,"#263643","#b8dfdc","#64858d","#2f4e56","#0a141e","#50747b");
  function arrow(x,y,len,color) {
    const s=Math.sign(len);
    line(x,y,x+len,y,color,4);
    line(x+len-16*s,y-9,x+len,y,color,4);line(x+len-16*s,y+9,x+len,y,color,4);
  }
  function air(view,t,u) {
    const wind=view==="headwind"?1:view==="tailwind"?-1:0;
    const phase=t*.48;
    if(wind){
      c.save();
      c.translate(0,7*sin(phase*4));c.rotate(.08);
      c.fillStyle=metal(-31,60);
      const body=new Path2D("M-222 -5 Q-210 -14 -184 -16 Q-163 -29 -125 -28 L144 -22 L204 -84 L230 -84 L206 4 Q177 22 84 24 L-120 24 Q-208 22 -222 -5");
      c.fill(body);
      band(-175,-15,27,7,"#14313a");
      for(let i=0;i<29;i++)disk(-126+i*9,-8,2.5,"#162029");
      band(-180,3,329,2,gold);
      c.fillStyle=metal(-3,60);
      c.fill(new Path2D("M-56 0 L98 45 L120 45 L42 0Z"));
      band(-42,20,54,27,metal(20,27));c.restore();
      const len=wind>0?154:349;
      arrow(len/2,216,-len,gold);
      text("GROUND SPEED",0,267,23,white,"monospace","center");
      arrow(-wind*109,-193,wind*218,mint);
      text("WIND",0,-222,23,mint,"monospace","center");
      for(let j=-2;j<=2;j++){
        const x=-280+((j+4)*108-phase*len*1.5%540+540)%540;
        band(-x,153,50,3,"#ffefccbb");
      }
      return;
    }
    c.rotate(-.08);
    function profile(f){
      return 144*(.2969*sqrt(f)-.126*f-.3516*f*f+.2843*f*f*f-.1036*f**4)*2.6;
    }
    const foil=new Path2D();
    for(let j=0;j<=400;j++){
      const f=j<=200?j/200:2-j/200;
      foil.lineTo(-220+440*f,-24*sin(f*PI)+(j<200?-1:1)*profile(f));
    }
    for(let j=-18;j<=18;j++){
      if(!j)continue;
      const flow=x=>{
        const f=clamp((x+220)/440);
        const dist=abs(j)*11;
        return j*11+(-24*sin(f*PI)+Math.sign(j)*profile(f))*exp(-dist/187);
      };
      const trail=(x0,x1,w,col)=>{
        c.beginPath();for(let x=x0;x<=x1;x+=2)c.lineTo(x,flow(x));c.strokeStyle=col;c.lineWidth=w;c.stroke();
      };
      trail(-300,300,1,"#ccecea59");
      const x=-329+((t*.56+20+j*.618)%1)*752;
      trail(x-126,x,2.2,gradient(x-126,0,x,0,"#deedf000",j%4?mint:white));
    }
    c.fillStyle=gradient(-35,-80,0,53,white,"#95c4c7","#253f4a","#08111c","#699497");c.fill(foil);
    c.save();c.clip(foil);
    for(let j=-170;j<170;j+=65){
      disk(j,-18,14,"#0c222a");ring(j,-18,15,"#eaffefaa");
    }
    for(let x=-210;x<220;x+=5)line(x,-100,x+26,80,"#b3e9ee22");
    c.restore();c.strokeStyle=white;c.lineWidth=1.5;c.stroke(foil);
    c.rotate(.08);arrow(-180,-257,235+100*ease(u*2),mint);
    text("RELATIVE FLOW",-180,-281,21,mint,"monospace");
  }
  function interferometer(view,t,u,prior,blend) {
    if(view==="signal"){
      for(let i=-4;i<=4;i++)line(-222,i*50,222,i*50,"#89c5bf33");
      for(let j=0;j<2;j++){
        c.beginPath();
        for(let x=-226;x<=226;x++)c.lineTo(x,90*sin(x*.036-3*t+j*sin(3*u)*1.1));
        c.strokeStyle=j?gold:mint;c.lineWidth=4;c.stroke();
        disk(-151+j*170,235,6,c.strokeStyle);
        text(j?"ARM B":"ARM A",-133+j*170,241,22,white,"monospace");
      }
      return;
    }
    const close=view==="mirror";
    const follow=close&&prior==="split"?blend:1;
    const length=close?mix(368,404,follow):368;
    const delta=close?24*sin(t*3)*follow:0;
    c.save();c.translate(-185,close?187*(1-follow):187);
    function arm(phi,shift){
      c.save();c.rotate(phi);
      const l=length+shift;
      band(0,-36,l,72,metal(-36,72));
      for(let x=37;x<l-24;x+=65){
        band(x,-42,12,84,metal(-42,84));
        line(x,-39,x,39,"#ffffdaa9",1);
      }
      band(0,-15,l,30,"#03171b");
      band(l,-68,18,136,metal(-68,136));
      line(l,-65,l,65,mint,5);
      const pos=l*(close&&prior==="split"?1:ease(u*4));
      line(0,0,pos,0,"#fa73484f",14);line(0,0,pos,0,gold,3);
      const f=1-abs((t*1.3)%2-1);
      pulse(f*pos,0,t,gold);
      if(u>.23){
        line(l,-10,l*(1-ease((u-.23)*4)),-10,mint,2);
        bloom(l,0,62,gold);
      }
      c.restore();
    }
    arm(0,delta);
    if(!close||follow<1){
      c.save();if(close)c.globalAlpha*=1-follow;
      arm(-PI/2,0);
      ring(0,0,88,mint,2,-PI/2,0);
      text("90°",82,-74,32,white,"Georgia");
      line(100,-296,350,-296,"#99bcb19b");
      for(let i=0;i<=26;i++)line(100+9.6*i,-296,100+9.6*i,-296-(i%5?6:18),mint);
      c.restore();
    }
    if(close){
      c.globalAlpha*=follow;
      line(length,-160,length,156,"#fff9dd66",1);
      arrow(length-105,-119,105+delta,gold);
      text("MIRROR",length-110,-147,23,white,"monospace");
    }
    if(close&&prior==="split")c.globalAlpha=1;
    disk(0,0,52,metal(-50,100));disk(0,0,38,"#193f49");
    line(-28,28,28,-28,white,4);bloom(0,0,70,gold,.5);c.restore();
  }

  const captions={
    section:["Air","speed","Air moving past the wing"],
    headwind:["Head","wind","Same airspeed · less ground speed"],
    tailwind:["Tail","wind","Same airspeed · more ground speed"],
    split:["Split","beam","Two paths at right angles"],
    mirror:["Mirror","shift","Displacement exaggerated"],
    signal:["Return","signal","Relative phase · illustrated"],
    body:["Body","waves","Through the interior"],
    surface:["Surface","waves","Along the outer crust"],
    arrival:["First","arrival","Body waves arrive earlier"],
    worlds:["Inner","planets","Four neighboring worlds"],
    names:["Worlds","named","Examples from our solar system"]
  };
  const draws={flow:air,seismic:quake,optics:interferometer,orbit};
  const fields={flow:"AERODYNAMICS",optics:"INTERFEROMETRY",seismic:"SEISMOLOGY",orbit:"SOLAR SYSTEM"};
  function lettering(view,f,ind) {
    const [title,accent,detail]=captions[view];
    const left=type.x+(type.x?38:70), w=type.w-104;
    const y=scene.topic==="optics"?325:scene.topic==="flow"?253:293;
    c.translate(left,y);
    const open=ease(f/14);
    c.translate(0,10*(1-open));
    const tone=scene.topic==="seismic"?gold:mint;
    text(fields[scene.topic],3,-73,23,tone,"monospace");
    line(2,-46,w,-46,"#d9eeeb61");
    const height=min(142,w*1.89/max(title.length,accent.length));
    c.font=height+"px Georgia";c.textAlign="left";c.fillStyle=white;c.fillText(title,0,height*.77,w);
    c.font="italic "+(height*1.08)+"px Georgia";c.fillText(accent,0,height*1.67,w);
    const baseline=height*1.67+84;
    text(detail,4,baseline,27,white,"Arial","left",w);
    for(let i=0;i<scene.beats.length;i++)
      band(4+i*51,baseline+42,42,3,i<=ind?tone:"#f1f1e53d");
  }

  // Camera moves in screen coordinates. The reference silhouette and annotation
  // follow the same transform; the bottom of the frame belongs to Studio.
  const extents = {
    section:[302,302,290,230], headwind:[283,283,255,280],
    tailwind:[283,283,255,280], split:[245,280,248,243],
    mirror:[250,293,172,175], signal:[237,237,210,260],
    scale:[262,262,247,245], body:[270,270,270,270],
    surface:[270,270,270,270], arrival:[270,270,270,270],
    names:[240,257,300,280], worlds:[240,257,300,280]
  };
  function nucleus(time,u) {
    const points=[];
    // Rotate the constituent spheres and sort back-to-front. Schematic only.
    for(let i=0;i<32;i++){
      const a=i*2.39996+time*.36, y=1-(2*i+1)/32;
      const r=151*sqrt(1-y*y);
      points.push({x:r*cos(a),y:y*151,z:r*sin(a),warm:i%2});
    }
    bloom(0,0,310,"#ee9553",.46);
    for(const {x,y,z,warm} of points.sort((a,b)=>a.z-b.z)){
      const f=710/(710-z), px=x*f, py=y*f, R=57*f;
      const tint=warm?["#ffecd0","#f09350","#8d4526","#281213"]:
        ["#e5fafd","#74bfce","#23526a","#091724"];
      disk(px,py,R,stops(c.createRadialGradient(px-R*.38,py-R*.41,1,px,py,R),tint));
      disk(px,py,R,"rgba(4,9,15,"+(.29*(1-z/151))+")");
    }
    const extent=230*ease(u*4);
    for(const sign of [-1,1]){
      line(sign*extent,-222,sign*extent,225,"#ffefc187",2);
      line(sign*extent,240,0,240,gold,2);
    }
  }
  captions.scale=["Atomic","nucleus","Mirror shift is much smaller"];
  const compact={
    body:"Body waves", surface:"Surface waves", arrival:"First arrival",
    split:"Beam splitter", mirror:"Mirror shift", section:"Airspeed",
    scale:"Atomic nucleus", names:"Planet names", worlds:"Inner planets",
    headwind:"Headwind", tailwind:"Tailwind", signal:"Return signal"
  };
  function drawSubject(view,t,u,prior,blend) {
    c.save();
    if(view==="scale")nucleus(t,u);
    else draws[scene.topic](view,t,u,prior,blend);
    c.restore();
  }
  function marker(view,label,p,z,x,y,pair,side) {
    if(label==="none"&&!pair)return;
    const s=extents[view], tilt=1-ease(p/14);
    c.save(); c.globalAlpha*=1-tilt;
    const heading=label==="heading";
    const detail=heading||view==="mirror"||view==="scale";
    const caption=compact[view];
    const size=pair?49:heading?77:48;
    if(pair){
      text(caption,x,100+tilt*10,size,white,"Georgia","center");
      c.restore();return;
    }

    const edge=x+side*z*(side>0?s[1]:s[0]);
    const available=side===1?1920-edge:edge;
    const len=min(145,available*.26);
    const base=edge+side*len;
    const baseline=max(155,y-82);
    const align=side>0?"left":"right";
    const width=available-len-49;
    if(width<155){c.restore();return;}
    const reveal=ease(p/15);
    line(edge,baseline+18,edge+side*len*reveal,baseline+18,mint,2);
    disk(edge,baseline+18,5,mint);
    text(caption,base,baseline+tilt*12,size,white,"Georgia",align,width);
    if(detail)text(captions[view][2],base,baseline+62,25,white,"Arial",align,width);
    c.restore();
  }
  function widescreen(b,next,i,frame,u,time,progress,since,prior) {
    const a=b.stage, n=next.stage;
    const paired=!!a.recall, continuous=b!==next&&n.recall===a.recall;
    const f=continuous?ease(u):0;
    let x=1920*mix(a.x,n.x,f), y=1080*mix(a.y,n.y,f);
    const z=mix(b.zoom,next.zoom,f);
    const drift=b===next?1-.085*(1-ease(u)):1;
    const safe=scene.safeBottom;
    // Match the background's parallax to the lens, independent of play order.
    c.save();
    c.translate(960,450); c.scale(1+.06*z,1+.06*z);
    c.translate(-960+(x-960)*.067,-450+(y-450)*.08);
    backdrop(time+scene.origin/30); c.restore();
    masked({x:0,y:0,w:1920,h:safe},()=>{
      if(spatial){
        const age=i&&scene.beats[i-1].stage.label!==a.label?frame-b.frame:since;
        const fade=continuous&&next.stage.label!==a.label?ease((next.frame-frame)/10):1;
        window.atlasViews=spatial(c,{view:b.view,stage:a,x,y,zoom:z,time,progress,safe,
          labelAlpha:ease(age/14)*fade,caption:compact});
        return;
      }
      const fit=(v,cx,cy,target)=>{
        const [l,r,up,down]=extents[v];
        return min(target,(cx-36)/l,(1884-cx)/r,(cy-(paired?130:27))/up,(safe-cy-24)/down);
      };
      if(paired){
        x=a.x<.5?min(522,x):max(1398,x);
        y=max(450,y);
      }
      const scale=fit(b.view,x,y,z*drift*(paired?1.15:1.32));
      const blend=prior?ease(since/16):1;
      const draw=(v,cx,cy,mag,old,alpha)=>{
        c.save(); c.translate(cx,cy); c.scale(mag,mag); c.globalAlpha*=alpha;
        drawSubject(v,time,progress,old,blend); c.restore();
      };
      if(paired){
        const px=1920-x;
        const size=min(scale,fit(a.recall,px,y,scale));
        draw(a.recall,px,y,size,null,1);
        marker(a.recall,"pin",since,size,px,y,true);
        line(960,116,960,825,gradient(960,116,960,825,"#edffff00","#edffff70","#edffff00"),1.3);
        draw(b.view,x,y,size,null,1);
      }else if(scene.topic==="seismic"||prior==="split"&&b.view==="mirror"){
        draw(b.view,x,y,scale,prior,1);
      }else{
        if(prior&&blend<1)draw(prior,x,y,fit(prior,x,y,scale),null,1-blend);
        draw(b.view,x,y,scale,null,blend);
      }
      // Hold a pin to one side throughout a camera traverse, even when
      // the subject passes the center. Fade off before the next unlabelled beat.
      let first=i,last=i;
      const moves=scene.beats;
      while(first>0 && moves[first-1].view===b.view)first--;
      while(last+1<moves.length && moves[last+1].view===b.view)last++;
      const track=moves.slice(first,last+1).map(m=>m.stage.x);
      const side=min(...track)+max(...track)>1?-1:1;
      c.save();
      if(continuous&&next.stage.label!==a.label)c.globalAlpha*=ease((next.frame-frame)/10);
      marker(b.view,a.label,i&&moves[i-1].stage.label!==a.label?frame-b.frame:since,scale,x,y,paired,side);
      c.restore();
    });
  }

  window.seekTo=seconds=>{
    const frame=min(scene.frames-1,max(0,Math.round(seconds*scene.fps)));
    let i=0,time=0;
    const beats=scene.beats;
    while(i+1<beats.length&&beats[i+1].frame<=frame){
      time+=(beats[i+1].frame-beats[i].frame)*beats[i].speed/scene.fps;i++;
    }
    const b=beats[i],next=beats[i+1]||b, elapsed=frame-b.frame;
    const u=elapsed/((beats[i+1]?.frame??scene.frames)-b.frame);
    time+=elapsed*b.speed/scene.fps;
    const travel=ease(u);
    let first=i, last=i;
    while(first>0&&beats[first-1].view===b.view)first--;
    while(last+1<beats.length&&beats[last+1].view===b.view)last++;
    const since=frame-beats[first].frame;
    const progress=since/((beats[last+1]?.frame??scene.frames)-beats[first].frame);
    // Keep the mirrors, tips and labels inside the available specimen width.
    const radius={mirror:265,section:235,signal:231,split:256,headwind:239,
                  tailwind:239,body:247,surface:259,arrival:259,names:231,worlds:231}[b.view];
    const desired=mix(b.zoom,next.zoom,travel)*(1+.07*ease(frame/scene.frames));
    const zoom=min(desired,301/radius);
    const tx=mix(b.pan,next.pan,travel), ty=mix(b.tilt,next.tilt,travel);
    c.setTransform(1,0,0,1,0,0);c.globalAlpha=1;
    if(scene.side==="canvas"){
      const prior=first?beats[first-1].view:null;
      widescreen(b,next,i,frame,u,time,progress,since,prior);
      return;
    }
    backdrop(time);
    masked(type,()=>lettering(b.view,since,i));
    masked(hero,()=>{
      c.translate(center,446);
      c.scale(zoom*hero.w/630,zoom*hero.w/630);
      const room=max(0,301/zoom-radius);
      c.translate(-tx*min(64,room),-ty*min(58,max(0,382/zoom-305)));
      const draw=draws[scene.topic];
      const prior=first?beats[first-1].view:null;
      const blend=prior?ease(since/15):1;
      // A change of evidence on the same specimen should retain its position.
      if(scene.topic==="seismic" || (prior==="split"&&b.view==="mirror")){
        draw(b.view,time,progress,prior,blend);
        return;
      }
      if(blend<1){
        c.save();c.globalAlpha=1-blend;c.scale(1-.08*blend,1-.08*blend);
        draw(prior,time,1,null,1);c.restore();
      }
      c.save();c.globalAlpha=blend;c.scale(.88+.12*blend,.88+.12*blend);
      draw(b.view,time,progress,prior,blend);c.restore();
    });
  };
  window.seekTo(0);
})();
