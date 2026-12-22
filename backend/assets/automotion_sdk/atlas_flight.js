// Installed subject, lengths in fuselage diameters. No clip identifiers or timestamps.
window.createAtlasSubject = (api,canvas) => {
  "use strict";
  const {Mesh,camera,studio}=api;
  const stage=studio(canvas.width,canvas.height);
  if(!stage)return null;
  const {PI,sin,cos,sqrt,exp,min,max}=Math, tau=2*PI;
  const pearl=[.94,.97,1,.29], metal=[.54,.64,.73,.94], glass=[.009,.045,.085,.32];
  const blue=[.012,.115,.21,.28], teal=[.02,.64,.69,.28], amber=[1,.54,.14,.46];
  const carbon=[.029,.052,.074,.08], rubber=[.019,.023,.036,.02];
  const smooth=t=>{t=max(0,min(1,t));return t*t*(3-2*t);};
  const mix=(a,b,t)=>a+(b-a)*t;
  const curve=(profile,t)=>{
    const i=min(profile.length-2,Math.floor(t));
    return profile[i].map((x,j)=>mix(x,profile[i+1][j],t-i));
  };
  // Shared section and swept lifting surfaces. Cosine spacing resolves the leading edge.
  function foil(t,side){
    const thickness=.79*(.2969*sqrt(t)-.126*t-.3516*t*t+.2843*t**3-.1015*t**4);
    return .104*t*(1-t)+side*thickness;
  }
  const chord=t=>(1-cos(PI*t))*.5;
  function airfoil(mesh,transform){
    for(const side of [-1,1]){
      for(const [a,b,mat] of [[0,.14,metal],[.14,.71,pearl],[.71,.716,blue],[.716,.94,pearl],[.94,1,metal]]){
        mesh.patch(32,16,mat,(u,v)=>{
          const x=chord(mix(a,b,u));
          return transform(x,foil(x,side),v);
        });
      }
    }
  }
  function specimen(){
    const mesh=new Mesh();
    const sweep=(x,y,v)=>[(x-.5)*(1-.53*v)+.61*v,y*(1-.53*v)+.09*v,-1.28*v];
    airfoil(mesh,sweep);
    // Lap joints and a brushed edge catch the grazing light at shallow angles.
    for(let i=0;i<7;i++){
      mesh.patch(96,1,i?metal:blue,(u,v)=>{
        const x=chord(u);
        return sweep(x,foil(x,1)+.0005,i*.15+.003*v);
      });
    }
    function face(a,b,z,mat) {
      mesh.patch(104,1,mat,(u,v)=>{
        const x=chord(u);
        return [x-.5,mix(foil(x,-1),foil(x,1),mix(a,b,v)),z];
      });
    }
    face(0,1,0,metal);face(.032,.968,.0006,blue);
    face(.08,.92,.001,carbon);
    for(const t of [.09,.29,.49,.68,.84]){
      const height=foil(t,1)-foil(t,-1), r=.32*height;
      const cx=t-.5,cy=.104*t*(1-t);
      mesh.patch(48,4,metal,(u,v)=>[cx+r*(1-.13*v)*cos(tau*u),cy+r*(1-.13*v)*sin(tau*u),.001+.004*sin(PI*v)]);
      mesh.patch(48,1,rubber,(u,v)=>[cx+r*.88*v*cos(tau*u),cy+r*.88*v*sin(tau*u),.0014]);
    }
    for(const t of [.18,.394,.59,.765]){
      mesh.patch(3,1,amber,(u,v)=>[t-.5+.005*u,foil(t,2*v-1)*.94,.002]);
    }
    return mesh;
  }

  function aircraft(){
    const m=new Mesh();
    // Rings follow the changing center line through the nose and tapered tail cone.
    const hull=[[-4.95,.01,-.11],[-4.91,.13,-.1],[-4.75,.26,-.085],[-4.48,.35,-.045],
      [-4.17,.464,-.012],[-3.89,.5,0],[2.6,.5,0],[3.34,.459,.03],[4.1,.335,.13],
      [4.78,.17,.254],[5.05,.046,.29]];
    const shell=(t,a,off=0)=>{
      const [x,r,y]=curve(hull,t);
      return [x,y+(r+off)*sin(a),(r+off)*cos(a)];
    };
    m.patch(hull.length-1,84,pearl,(u,v)=>shell(u*(hull.length-1),v*tau));
    for(const sign of [-1,1]){
      function skin(a,b,offset=.003){
        const [x,y,z]=shell(a,b,offset);return [x,y,sign*z];
      }
      for(const [a,b,mat] of [[-1.572,-.44,blue],[-.44,-.37,teal],[-.37,-.34,amber]]){
        m.patch(90,14,mat,(u,v)=>skin(u*10,mix(a,b,v)+.8*smooth((u-.63)*3)*v));
      }
      for(const [a,b] of [[2.12,2.92],[2.99,3.44],[3.51,3.96]]){
        m.patch(12,4,glass,(u,v)=>skin(mix(a,b,u)+.35*v,.21+.38*v+.38*(1-u)*(a<2.5?1:0)));
      }
      for(let i=0;i<34;i++){
        const x=-3.42+i*.175;
        if(i===14||i===15)continue;
        m.patch(16,1,glass,(u,v)=>[x+.042*v*cos(u*tau),.116+.066*v*sin(u*tau),sign*sqrt(.503**2-(.116+.066*v*sin(u*tau))**2)]);
      }
      for(const x of [-3.69,2.58]){
        for(const dx of [-.09,.09]){
          m.patch(1,12,metal,(u,v)=>[x+dx+.009*u,.504*sin(v*1.14-.49),sign*.504*cos(v*1.14-.49)]);
        }
      }
      airfoil(m,(x,y,t)=>[-1.18+2.85*t+x*(2.17-1.74*t),-.22+.53*t+y*(1.8-1.57*t)+.46*t**17,sign*(.32+4.69*t)]);
      airfoil(m,(x,y,t)=>[3.45+1.06*t+x*(1.28-.91*t),.13+.34*t+y,sign*(.08+1.63*t)]);
      // Tailplane stripe follows the fin taper.
      for(const [a,b,mat] of [[0,.52,blue],[.52,.58,amber],[.58,.87,teal],[.87,1,blue]]){
        m.patch(16,1,mat,(u,v)=>{
          const t=mix(a,b,v);
          return [2.58+1.9*t+u*(2.07-1.58*t),.28+t*1.63,sign*(.022+.078*sin(PI*u)*(1-.7*t))];
        });
      }
      // Recessed turbofan, separate lip, bypass case, hub, blades and pylon.
      const z=sign*1.62, y=-.58;
      const pod=(x,r,a)=>[x,y+r*sin(a),z+r*cos(a)];
      function turn(profile,mat){
        m.patch(profile.length-1,52,mat,(u,v)=>{
          const [x,r]=curve(profile,u*(profile.length-1));return pod(x,r,tau*v);
        });
      }
      turn([[-1.52,.378],[-1.31,.414],[-.88,.41],[-.58,.32]],blue);
      turn([[-1.52,.378],[-1.59,.353],[-1.595,.315],[-1.55,.308]],metal);
      turn([[-1.55,.308],[-1.36,.305],[-1.36,.001]],carbon);
      turn([[-1.52,.01],[-1.47,.071],[-1.39,.088]],metal);
      turn([[-.65,.253],[-.25,.201],[-.13,.04]],metal);
      for(let i=0;i<22;i++)m.patch(5,2,metal,(u,v)=>pod(-1.38-.03*v,.07+.234*u,i*tau/22+.31*u+.13*v));
      m.quad(metal,[-1.31,-.24,z],[-.5,-.43,z],[.38,0,z],[-.48,-.025,z]);
    }
    return m;
  }
  const cache=new Map();
  function model(section){
    if(!cache.has(section)){
      const mesh=section?specimen():aircraft();
      const probes=[];
      for(let i=0;i<mesh.data.length;i+=10)probes.push(mesh.data.slice(i,i+3));
      cache.set(section,{gpu:stage.upload(mesh),probes});
    }
    return cache.get(section);
  }

  function stream(ctx,camera,time) {
    // Stream ribbons wrap the same section used for the solid. A small forward
    // offset keeps the moving highlights in front of its cut face.
    for(let band=-6;band<=6;band++){
      if(!band)continue;
      const side=Math.sign(band), j=Math.abs(band);
      const tint=side>0?"130,240,250":"255,188,112";
      const sample=x=>{
        const t=min(1,.5*(x+sqrt(x*x+.0025))), dist=x-t;
        const y=foil(t,side)*exp(-.19*(j-1))+.003*sin(8*x+time*2+j);
        return camera.point([x-.5,side*(.007+.032*j)+y*exp(-20*dist*dist),.013]);
      };
      function trace(start,len,n){
        ctx.beginPath();ctx.moveTo(...sample(start));
        for(let i=1;i<=n;i++)ctx.lineTo(...sample(start+len*i/n));
        ctx.stroke();
      }
      ctx.strokeStyle="rgba("+tint+", "+(.29-.026*j)+")";ctx.lineWidth=1.6;
      trace(-1,3,220);
      ctx.save();ctx.shadowColor="#063353ce";ctx.shadowBlur=4;
      const period=.47;
      const offset=(time*(.43+.025*sin(j*7))+j*.197)%period;
      for(let x=-1+offset;x<2;x+=period){
        const g=ctx.createLinearGradient(...sample(x-.17),...sample(x));
        g.addColorStop(0,"rgba("+tint+",0)");g.addColorStop(1,"rgba("+tint+",.96)");
        ctx.strokeStyle=g;ctx.lineWidth=3.2-j*.21;trace(x-.17,.17,22);
      }
      ctx.restore();
    }
  }
  function runway(c,w,h,time,tail,progress){
    const road=h-130, t=time*(tail?1.48:1);
    const shade=c.createLinearGradient(0,road-48,0,h);
    shade.addColorStop(0,"#07111b00");shade.addColorStop(.48,"#111e2d");
    shade.addColorStop(1,"#08132000");
    c.fillStyle=shade;c.fillRect(0,road-48,w,178);
    for(let j=0;j<3;j++){
      const pitch=[74,200,590][j], y=road+j*j*21+progress*15;
      const dx=t*pitch*1.65%pitch;
      for(let x=dx-pitch;x<=w;x+=pitch){
        c.fillStyle=["#ffdc8abb","#f3c287","#cedcee88"][j];
        c.fillRect(x,y,[5,15,240][j],[2,4,7][j]);
        if(j===1){
          const g=c.createRadialGradient(x+9,y,0,x+9,y,28);
          g.addColorStop(0,"#ffa8549f");g.addColorStop(1,"#ff822000");
          c.fillStyle=g;c.fillRect(x-20,y-28,56,56);
        }
      }
    }
  }
  // Ground reference stays in screen space even when the camera tracks the subject.
  // Both wind cases use the same indicated airspeed. Lengths are qualitative.
  function vectors(c,width,height,time,tail,paired,alpha){
    c.save();
    c.translate(width/2,height-64);
    c.globalAlpha=alpha;
    c.fillStyle="#fff2ce";c.font="26px monospace";c.textAlign="center";
    c.shadowColor="#061528";c.shadowBlur=5;
    c.fillText(paired?"GROUND SPEED  ·  SAME AIRSPEED":"GROUND SPEED",0,36);
    const span=min(width*.32,395)*(tail?1:.52);
    c.strokeStyle="#ffd08a";c.lineWidth=4;
    c.beginPath();c.moveTo(span,0);c.lineTo(-span,0);
    c.moveTo(-span+19,-9);c.lineTo(-span,0);c.lineTo(-span+19,9);c.stroke();
    c.restore();
    const dir=tail?-1:1;
    c.save();c.translate(width/2,0);c.scale(dir,1);
    const size=width*.24;
    const g=c.createLinearGradient(-size,0,size,0);
    g.addColorStop(0,"#72ede500");g.addColorStop(1,"#a2fcf4");
    c.strokeStyle=g;c.lineWidth=3;c.lineJoin="round";
    for(const row of [-1,0,1]){
      const y=183+row*22, end=size*(1-.27*Math.abs(row));
      c.beginPath();c.moveTo(-size,y);c.lineTo(end,y);
      c.moveTo(end-14,y-7);c.lineTo(end,y);c.lineTo(end-14,y+7);c.stroke();
      c.fillStyle="#eeffff";
      const phase=(time*.78+row*.18+1)%1;
      c.fillRect(mix(-size,end-20,phase),y-2,19,4);
    }
    c.restore();
  }

  return function render(c,{view,stage:pose,x,y,zoom,time,progress,safe,labelAlpha,caption}){
    const paired=!!pose.recall, W=canvas.width, w=paired?W/2:W;
    const states=[];
    const draw=(kind,left)=>{
      const section=kind==="section", tail=kind==="tailwind", asset=model(section);
      const p=smooth(progress), lift=tail||paired?0:p;
      const top=section?145:222, bottom=safe-(section?35:138+75*lift);
      const anchor=[paired?w/2:x,section?y+80:y+120-lift*185];
      const cam=camera({
        target:section?[0,0,-.12]:[0,.18,0],
        yaw:section?mix(-.54,.24,p):mix(-.82,-.22,p),
        elevation:section?.47-.31*p:.095-.16*p,
        roll:section?.068-.13*p:.018+.144*lift,
        distance:section?2.1:18,
        span:section?w*.55*zoom:w*.08*zoom*(.89+.11*p),
        frame:[w*.045,top,w*.91,bottom-top],anchor,probes:asset.probes
      });
      c.save();c.translate(left,0);c.beginPath();c.rect(0,0,w,safe);c.clip();
      if(!section){
        runway(c,w,safe,time,tail,p);
        vectors(c,w,safe,time,tail,paired,paired?1:pose.label==="none"?0:labelAlpha);
      }
      stage.draw(c,asset.gpu,cam);
      if(section)stream(c,cam,time);
      if(paired||pose.label!=="none"){
        c.save();c.globalAlpha=paired?1:labelAlpha;
        c.fillStyle="#fff9e9";c.textAlign="center";
        const size=pose.label==="heading"&&!paired?73:56;
        c.font=size+"px Georgia";
        const center=paired?w/2:max(220,min(w-220,x));
        c.fillText(caption[kind],center,101);
        if(section&&!paired&&center>440){
          c.font="22px monospace";
          c.fillStyle="#9de7f7";
          c.textAlign="left";
          c.fillText("RELATIVE FLOW  →",44,89);
        }
        if(section&&!paired&&pose.label==="pin"){
          const [u,v]=cam.point([-.27,foil(.23,1)+.05,.013]);
          c.strokeStyle="#ddffffa8";c.lineWidth=1.6;c.beginPath();
          c.moveTo(center,125);c.lineTo(u,125);c.lineTo(u,v);c.stroke();
          c.beginPath();c.arc(u,v,5,0,tau);c.fill();
        }
        c.restore();
      }
      c.restore();
      states.push({view:kind,triangles:asset.gpu.count/3,focal:cam.focal});
    };
    if(paired){
      draw(pose.recall,x<W/2?w:0);
      c.fillStyle="#ffffff54";c.fillRect(w-1,49,2,safe-80);
    }
    draw(view,paired&&x>=W/2?w:0);
    return states;
  };
};
