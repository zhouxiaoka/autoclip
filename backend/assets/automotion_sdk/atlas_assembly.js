// Interpret validated scene data only. Geometry is compiled once per shot;
// poses are absolute, so random access and sequential capture agree.
window.createAtlasSubject = (api,canvas,design) => {
  "use strict";
  const gpu=api.studio(canvas.width,canvas.height);
  if(!gpu)return null;
  const {sin,cos,PI,min,max,abs,floor,hypot}=Math, rad=PI/180;
  const take=design.shots[0];
  const add=(a,b)=>a.map((v,i)=>v+b[i]);
  const scale=(a,f)=>a.map(x=>x*f);
  const lerp=(a,b,t)=>a.map((x,i)=>x+(b[i]-x)*t);
  const cross=([a,b,c],[x,y,z])=>[b*z-c*y,c*x-a*z,a*y-b*x];
  const unit=v=>scale(v,1/(hypot(...v)||1));
  const ease=t=>t*t*(3-2*t);
  const transform=(m,[x,y,z])=>[0,1,2].map(i=>x*m[i]+y*m[i+3]+z*m[i+6]);
  const aroundY=([x,y,z],a)=>[x*cos(a)+z*sin(a),y,z*cos(a)-x*sin(a)];
  function rotate([x,y,z],[a,b,c]){
    [y,z]=[y*cos(a)-z*sin(a),y*sin(a)+z*cos(a)];
    [x,y,z]=aroundY([x,y,z],b);
    return [x*cos(c)-y*sin(c),x*sin(c)+y*cos(c),z];
  }

  function tube(mesh,part,mat){
    // Catmull-Rom path and parallel-transported cross sections.
    const path=part.path, steps=(path.length-1)*14;
    const centers=[];
    for(let i=0;i<=steps;i++){
      const u=i/14,j=min(floor(u),path.length-2),t=u-j;
      const a=path[max(0,j-1)], b=path[j], c=path[j+1], d=path[min(path.length-1,j+2)];
      centers.push(b.map((x,k)=>x+t*.5*(c[k]-a[k]+t*(2*a[k]-5*x+4*c[k]-d[k]+
        t*(3*(x-c[k])+d[k]-a[k])))));
    }
    let side=[1,0,0];
    const rings=centers.map((o,i)=>{
      const dir=unit(add(centers[min(steps,i+1)],scale(centers[max(i-1,0)],-1)));
      if(hypot(...cross(dir,side))<.01)side=abs(dir[1])<.8?[0,1,0]:[0,0,1];
      const normal=unit(cross(dir,side));
      side=unit(cross(normal,dir));
      return [o,side,normal];
    });
    mesh.patch(steps,12,mat,(u,v)=>{
      const [o,a,b]=rings[Math.round(u*steps)];
      return add(o,scale(add(scale(a,cos(v*2*PI)),scale(b,sin(v*2*PI))),part.radius));
    });
    return steps*13;
  }

  function compile(part){
    const rgb=part.color.slice(1).match(/../g).map(s=>parseInt(s,16)/255);
    const mat=[...rgb,{matte:.04,satin:.28,metal:.76,light:0}[part.finish]];
    const mesh=new api.Mesh();
    let stride=1;
    if(part.kind==="lathe"){
      // Keep a profile's steps sharp, with circular normals along each band.
      const arc=part.arc*rad;
      const band=2*85*10;
      for(let j=1;j<part.profile.length;j++){
        const [y,r]=part.profile[j-1], [Y,R]=part.profile[j];
        mesh.patch(1,84,mat,(u,v)=>{
          const radius=max(.0001,u?R:r);
          return [radius*sin(arc*v),u?Y:y,radius*cos(arc*v)];
        });
      }
      // Smooth neighboring rings across gentle curvature but preserve flanges.
      const data=mesh.data;
      for(let k=band;k<data.length;k+=band)for(let j=0;j<85;j++){
        const i=k+j*10+3, a=i-band/2;
        const v=data.slice(i,i+3), u=data.slice(a,a+3);
        if(v.reduce((s,x,n)=>s+x*u[n],0)>.85){
          const blended=unit(add(v,u));
          for(let n=0;n<3;n++)data[i+n]=data[a+n]=blended[n];
        }
      }
    }else if(part.kind==="tube"){
      stride=tube(mesh,part,mat);
    }else if(part.kind==="ellipsoid"){
      mesh.patch(48,32,mat,(u,v)=>{
        const a=u*2*PI, b=(v-.5)*(PI-.0001);
        return [cos(a)*cos(b),sin(b),sin(a)*cos(b)].map((x,i)=>x*part.size[i]/2);
      });
    }else{
      const half=scale(part.size,.5), bevel=min(...half)*.2;
      // Rounded cuboid with extra samples near each face's perimeter.
      for(let axis=0;axis<3;axis++)for(const sign of [-1,1]){
        const grid=(t,s)=>[-s,-s+bevel*.28,-s+bevel*.6,-s+bevel,0,
                            s-bevel,s-bevel*.6,s-bevel*.28,s][Math.round(8*t)];
        mesh.patch(8,8,mat,(u,v)=>{
          const p=half.map((h,i)=>i===axis?h*sign:grid(i===(axis+1)%3?u:v,h));
          const q=p.map((x,i)=>max(bevel-half[i],min(half[i]-bevel,x)));
          return add(q,scale(unit(add(p,scale(q,-1))),bevel));
        });
      }
    }
    const probes=[];
    // Each unique surface vertex participates in camera fitting.
    for(let i=0;i<mesh.data.length;i+=10)probes.push(mesh.data.slice(i,i+3));
    const model=gpu.upload(mesh);
    const motion=take.motion.find(m=>m.id===part.id);
    return (t,time)=>{
      const angles=scale(motion?add(part.rotate,scale(motion.spin,t)):part.rotate,rad);
      const origin=motion?add(part.at,lerp(motion.from,motion.to,t)):part.at;
      const axes=[[1,0,0],[0,1,0],[0,0,1]].map(v=>rotate(v,angles));
      return Array.from({length:part.copies},(_,i)=>{
        const angle=part.radial?i*2*PI/part.copies:0;
        const basis=axes.flatMap(axis=>aroundY(axis,angle));
        const offset=aroundY(add(origin,scale(part.step,i)),angle);
        return {model,basis,offset,probes,stride,
          pulse:[part.flow||0,time*(part.speed||0),part.finish==="light"?1:0]};
      });
    };
  }
  const build=design.parts.map(compile);
  function bounds(instances){
    const lo=[Infinity,Infinity,Infinity],hi=lo.map(x=>-x);
    for(const item of instances)for(const pt of item.probes){
      const p=add(transform(item.basis,pt),item.offset);
      for(let k=0;k<3;k++){
        lo[k]=min(lo[k],p[k]);hi[k]=max(hi[k],p[k]);
      }
    }
    return {lo,hi};
  }
  // Hold the framing reference across object motion. Re-centering every frame
  // would cancel translation (e.g. when an entire assembly accelerates).
  const samples=[0,.25,.5,.75,1].map(t=>bounds(build.flatMap(fn=>fn(t,0))));
  const lo=[0,1,2].map(i=>min(...samples.map(b=>b.lo[i])));
  const hi=[0,1,2].map(i=>max(...samples.map(b=>b.hi[i])));
  const target=lerp(lo,hi,.5), radius=hypot(...add(hi,scale(lo,-1)))/2;
  if(radius<.0001)throw Error("Empty geometry");
  const distance=radius*4.4;

  // Include both end poses in the fitting envelope. Without this guard
  // automatic lens compensation can hide relative travel.
  const travel=[];
  for(const t of [0,1])for(const item of build.flatMap(fn=>fn(t,0))){
    for(let k=0;k<item.probes.length;k+=7){
      travel.push(add(transform(item.basis,item.probes[k]),item.offset));
    }
  }
  const accents=design.parts.filter(p=>p.finish==="light");
  const tint=(accents[0]||design.parts[0]).color;
  return (ctx,{progress,time,safe})=>{
    const t=ease(progress), instances=build.flatMap(fn=>fn(t,time));
    const poses=take.camera;
    const [yaw,elevation,roll,zoom]=poses.length===2?lerp(...poses,t):
      lerp(lerp(poses[0],poses[1],t),lerp(poses[1],poses[2],t),t);
    const probes=travel.slice();
    for(const item of instances)for(const pt of item.probes){
      probes.push(add(transform(item.basis,pt),item.offset));
    }
    const w=canvas.width;
    const options={target,distance,yaw:yaw*rad,elevation:elevation*rad,roll:roll*rad,
      frame:[w*.052,safe*.061,w*.896,safe*.878],anchor:[w/2,safe/2],span:w/radius,probes};
    const fit=api.camera(options);
    const cam={...fit,focal:fit.focal*zoom};
    cam.cx=w/2+(fit.cx-w/2)*zoom;
    cam.cy=safe/2+(fit.cy-safe/2)*zoom;
    const pool=ctx.createRadialGradient(cam.cx,cam.cy,0,cam.cx,cam.cy,w*.45);
    pool.addColorStop(0,tint+"3a");pool.addColorStop(1,tint+"00");
    ctx.fillStyle=pool;ctx.fillRect(0,0,w,safe);
    gpu.drawSet(ctx,instances,cam);
    return [{view:"assembly",instances:instances.length,focal:cam.focal,yaw,elevation,roll}];
  };
};
