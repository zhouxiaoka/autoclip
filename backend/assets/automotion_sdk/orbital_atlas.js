// Orbital Atlas. One absolute clock for the plate, annotations and animated specimen.
// No fetches, random clock, HTML from the transcript, or dialogue layer.
(() => {
  "use strict";
  const canvas = document.querySelector("canvas");
  const c = canvas.getContext("2d", {alpha: false});
  const {sin, cos, PI, exp, sqrt} = Math;
  const tau = 2 * PI;
  const clamp = x => Math.max(0, Math.min(x, 1));
  const smooth = x => clamp(x) ** 2 * (3 - 2 * clamp(x));
  const ivory = "#faf5df", jade = "#8edaca", copper = "#ff965c";
  function paint(gradient, colors) {
    colors.forEach((v,i) => gradient.addColorStop(i / (colors.length - 1), v));
    return gradient;
  }
  const ramp = (x,y,a,b,...colors) => paint(c.createLinearGradient(x,y,a,b),colors);
  function dot(x,y,r,fill) {
    c.fillStyle=fill; c.beginPath(); c.arc(x,y,r,0,tau); c.fill();
  }
  function lens(x,y,r,tint) {
    dot(x,y,r,paint(c.createRadialGradient(x,y,0,x,y,r),[tint,tint.slice(0,7)+"24",tint.slice(0,7)+"00"]));
  }
  function path(width,color,draw) {
    c.lineWidth=width; c.strokeStyle=color; c.beginPath(); draw(); c.stroke();
  }
  function line(x,y,X,Y,color,width=1) {
    path(width,color,()=>{c.moveTo(x,y);c.lineTo(X,Y);});
  }
  function label(text,x,y,size,color,face="Arial",align="left") {
    c.font=size+"px "+face; c.fillStyle=color; c.textAlign=align; c.fillText(text,x,y);
  }

  // Static stippled paper and guilloché. Generated once, independent of seek order.
  const backing=document.createElement("canvas");
  backing.width=1920;backing.height=1080;
  c.fillStyle=ramp(0,0,1830,1020,"#051d22","#0d3838","#0b2529","#041819");
  c.fillRect(0,0,1920,1080);
  lens(1250,310,880,"#20847868");
  for(let i=0;i<260;i++){
    path(.8,i%8===0?"#ccefc33a":"#a0cec022",()=>{
      c.moveTo(-10,460+i*3);
      c.bezierCurveTo(840,1320+i*2,860,-810+i*6.1,2030,260+i*1.6);
    });
  }
  let seed=41;
  function random(){seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed/4294967296;}
  // Engraved meridians run off the page behind the two protected foreground islands.
  c.save();
  c.translate(1550,470);
  c.rotate(-.5);
  for(let i=0;i<210;i++){
    const f=i/210;
    path(i%14===0?1.5:1,i%14===0?"#aadece44":"#97dbcb20",()=>{
      c.ellipse(-90*f,0,383+520*f,382+28*sin(f*6),f*.73,0,tau);
    });
  }
  for(let i=0;i<1000;i++){
    const q=random()*tau,r=370+600*random();
    dot(r*cos(q),r*sin(q),random()*1.6,random()<.9?"#c8ebd35b":"#ffb16faf");
  }
  c.restore();
  const paper=c.getImageData(0,0,1920,1080);
  for (let i=0;i<paper.data.length;i+=4){
    const noise=8*(random()-.5);
    for(let j=0;j<3;j++)paper.data[i+j]+=noise;
  }
  c.putImageData(paper,0,0);
  backing.getContext("2d").drawImage(canvas,0,0);

  function air(t) {
    // Airfoil section, moving tracers, fixed ground speed. No quantitative scale.
    const boost=smooth((t-.26)*3);
    c.rotate(-.09);
    const x0=-262, span=535;
    function skin(x,side){
      const u=clamp((x-x0)/span);
      const depth=146*sqrt(u)*(1-u)**1.4;
      return -28*sin(PI*u)+side*depth;
    }
    for(let i=-19;i<=19;i++){
      if(i===0)continue;
      const y=i*13, side=Math.sign(i);
      const flow=x=>y+Math.exp(-Math.abs(y)/154)*
        (side*62*exp(-(((x+105)/185)**2))-32*exp(-((x/260)**2)));
      const color= i%4===0?"#a5e3c86c":"#cefce731";
      const trail=(x,len,w,col)=>path(w,col,()=>{
        for(let s=0;s<=len;s+=3)c.lineTo(x+s,flow(x+s));
      });
      trail(-328,656,1.4,ramp(-330,0,330,0,"#87ae9f00",color,color,color,"#87ae9f00"));
      const phase=(t*1.6+Math.max(0,t-.26)**2*1.45+Math.abs(i)*.618)%1;
      const x=phase*1020-540;
      c.globalAlpha=smooth((330-Math.abs(x))/95); trail(x-100,100,2.4,ramp(x-100,0,x,0,"#8ee7bf00",i%3?jade:copper));
      dot(x,flow(x),2.5,ivory);c.globalAlpha=1;
    }
    c.beginPath();
    for(let x=x0;x<=x0+span;x++)c.lineTo(x,skin(x,-1));
    for(let x=x0+span;x>=x0;x--)c.lineTo(x,skin(x,1));
    c.closePath();
    c.fillStyle=ramp(-230,-70,-210,60,"#fff9d9","#a3c2ac","#406e67","#132e34");c.fill();
    c.save();c.clip();
    for(let x=-255;x<275;x+=6)line(x,-100,x+25,72,"#0d242b44",1);
    for(let i=0;i<6;i++)dot(-198+i*61,-15,23-i*3,
      ramp(0,-39,0,5,"#011517","#295856"));
    c.restore();line(-255,-3,265,0,"#fee8bc6b",1);
    c.rotate(.09);
    label("AIRFLOW", -245,-287,18,jade,"monospace");
    line(-130,-293,170+77*boost,-293,copper,3);
    line(152+77*boost,-303,170+77*boost,-293,copper,3);
    line(152+77*boost,-283,170+77*boost,-293,copper,3);
  }

  function seismic(t) {
    const R=265, a=-2.68, b=-.46;
    const x=q=>cos(q)*R,y=q=>sin(q)*R;
    lens(0,0,355,"#82dcc550");
    dot(0,0,R,paint(c.createRadialGradient(-65,88,0,0,0,R),
        ["#fbb16a","#cc673d","#633932","#103b3c","#27736a","#0c2c36"]));
    for(let i=1;i<=94;i++){
      const r=R*i/94;
      path(i%18?1:2,i%18?"#feefc333":"#feefc38c",()=>c.arc(0,0,r,0,tau));
    }
    for(let i=0;i<720;i++){
      const q=i*tau/720, h=R+4+3*sin(38*q)+3*cos(86*q)+2*sin(12*q);
      line(x(q),y(q),h*cos(q),h*sin(q),i%5?"#cfe6bc":"#6cb8a2",2);
    }
    const through=smooth((t-.06)/.45), surface=smooth((t-.20)/.66);
    function ray(f,outer,col) {
      const point=u=>outer?[x(a+(b-a)*u),y(a+(b-a)*u)]:
        [x(a)+(x(b)-x(a))*u,y(a)+145*sin(PI*u)];
      path(5,col,()=>{for(let j=0;j<=180;j++)c.lineTo(...point(f*j/180));});
      const [px,py]=point(f); lens(px,py,49,col);dot(px,py,7,ivory);
    }
    ray(through,false,ivory);ray(surface,true,copper);
    dot(x(a),y(a),7,copper);dot(x(b),y(b),7,ivory);
    label("SURFACE",-2,-303,19,copper,"monospace","center");
    label("BODY",0,70,19,ivory,"monospace","center");
  }

  function optics(t) {
    const strain=14*sin((t-.46)*tau*2)*smooth((t-.44)*6);
    c.translate(-220,211);
    function arm(angle,end) {
      c.save();c.rotate(angle);
      const steel=ramp(0,-33,0,33,"#112627","#648881","#d5ddb9","#50776b","#1a3436","#011d21");
      c.fillStyle=steel;c.fillRect(0,-33,end,66);
      for(let x=42;x<end-25;x+=6)line(x,-31,x,31,"#032c2c55");
      for(let x=65;x<end-30;x+=74){
        c.fillStyle=steel;c.fillRect(x,-40,13,80);
        line(x,-40,x,40,"#f9ead988",2);
      }
      c.fillStyle="#031a1c";c.fillRect(0,-9,end,18);
      c.fillStyle=steel;c.fillRect(end,-52,23,104);
      line(end,-47,end,47,ivory,4);
      const distance=clamp((t-.04)*3.5)*end;
      c.shadowBlur=14;c.shadowColor=copper;
      line(0,0,distance,0,copper,4);
      if(distance>=end){
        const u=t*3%1;
        const p=end*(1-Math.abs(2*u-1));
        lens(p,0,35,"#ff8a48ba");dot(p,0,5,ivory);
      }
      c.restore();
    }
    arm(0,446+strain);arm(-PI/2,446-strain);
    dot(0,0,45,"#173739");dot(0,0,33,"#78a395");line(-22,22,22,-22,ivory,5);
    path(2,jade,()=>c.arc(0,0,88,-PI/2,0));
    label("90°",80,-72,26,ivory,"monospace");
    for(let j=0;j<2;j++){
      path(3,j?jade:copper,()=>{
        for(let x=0;x<=270;x++)c.lineTo(160+x,-248+44*sin(x*.047-t*9+j*strain*.09));
      });
    }
    label("RETURN SIGNALS",290,-333,18,jade,"monospace","center");
  }

  const topics={
    flow:[air,"Wing","section","Airspeed is relative to the air","FLOW   /   CROSS SECTION"],
    seismic:[seismic,"Seismic","waves","Two paths from one source","INTERIOR   /   SURFACE"],
    optics:[optics,"Laser","paths","Distance changes the signal","SCHEMATIC   /   MOTION ENLARGED"]
  };
  const [draw,first,second,sub,note]=topics[scene.topic];
  window.seekTo=seconds=>{
    const t=clamp(Math.round(seconds*scene.fps)/(scene.frames-1));
    const drift=42*(1-smooth(t));
    c.drawImage(backing,-drift,-drift/2,1920+drift*1.4,1080+drift);
    lens(1540,430,650,"#1777656a");
    c.save();
    const [l,r]=scene.boxes;
    c.beginPath();c.rect(l.x,l.y,l.w,l.h);c.clip();
    c.translate(l.x+12,l.y+40);
    c.scale(l.w/590,l.w/590);
    const intro=smooth(t*5);
    c.translate(0,24*(1-intro));
    c.strokeStyle=jade;c.lineWidth=2;c.beginPath();c.ellipse(40,47,43,16,-.54,0,tau);c.stroke();
    dot(40,47,11,ivory);dot(40+37*cos(t*5),47-22*cos(t*5)+16*sin(t*5),5,copper);
    label("F I E L D   N O T E S",114,55,19,jade,"monospace");
    label(first,0,232,130,ivory,"Georgia,serif");
    c.font="italic 135px Georgia,serif";c.fillStyle=ivory;c.fillText(second,0,352,540);
    line(5,410,56+425*intro,410,"#b3e6d97a",1);
    label(sub,5,475,30,ivory);
    label(note,5,528,18,jade,"monospace");
    c.restore();
    c.save();c.beginPath();c.rect(r.x,r.y,r.w,r.h);c.clip();
    c.translate(r.x+r.w/2,r.y+r.h/2);
    const scale=Math.min(r.w,r.h)/740*(.83+.2*smooth(t*3)+.05*t);
    c.scale(scale,scale);draw(t);c.restore();
  };
  window.seekTo(0);
})();
