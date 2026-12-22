// Offline stage for installed Atlas subjects. World space is Y-up, +Z toward camera.
// Projection, label anchors and the depth buffer use the same absolute frame pose.
window.AtlasSpatial = (() => {
  "use strict";
  const {sin,cos,min,max,abs,hypot} = Math;
  const dot = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
  const sub = (a,b) => a.map((v,i)=>v-b[i]);
  const cross = ([a,b,c],[x,y,z]) => [b*z-c*y,c*x-a*z,a*y-b*x];
  const unit = v => {const k=hypot(...v)||1;return v.map(x=>x/k);};

  class Mesh {
    data = [];
    indices = [];
    // A surface is sampled on a parametric grid. Start a new patch at a hard edge.
    patch(m,n,material,point) {
      const start=this.data.length/10, stride=n+1, points=[];
      for(let i=0;i<=m;i++)for(let j=0;j<=n;j++)points.push(point(i/m,j/n));
      for(let i=0;i<=m;i++)for(let j=0;j<=n;j++){
        const k=i*stride+j;
        const tangent=sub(points[i<m?k+stride:k],points[i?k-stride:k]);
        const bitangent=sub(points[j<n?k+1:k],points[j?k-1:k]);
        const normal=unit(cross(tangent,bitangent));
        this.data.push(...points[k],...normal,...material);
        if(i&&j){
          const a=start+k;
          this.indices.push(a-stride-1,a-stride,a,a,a-1,a-stride-1);
        }
      }
    }
    quad(mat,a,b,c,d) {
      this.patch(1,1,mat,(i,j)=>i?(j?c:b):(j?d:a));
    }
  }

  function camera({target,yaw,elevation,roll=0,distance,frame,anchor,span,probes}) {
    const front=[sin(yaw)*cos(elevation),sin(elevation),cos(yaw)*cos(elevation)];
    const horizontal=[cos(yaw),0,-sin(yaw)], vertical=cross(front,horizontal);
    const right=horizontal.map((x,i)=>x*cos(roll)+vertical[i]*sin(roll));
    const up=cross(front,right);
    const eye=front.map((v,i)=>target[i]+v*distance);
    const [x,y,w,h]=frame;
    function project(p){
      const ray=sub(p,eye), depth=-dot(ray,front);
      if(depth<=.1)throw Error("Atlas subject behind near plane");
      return [dot(ray,right)/depth,-dot(ray,up)/depth];
    }
    let left=Infinity,top=Infinity,bottom=-Infinity,end=-Infinity;
    for(const p of probes){
      const [u,v]=project(p);
      left=min(left,u);end=max(end,u);top=min(top,v);bottom=max(bottom,v);
    }
    // Constrain translation before reducing magnification. Do not zoom in
    // automatically when a long subject turns end-on.
    const focal=min(span*distance,w/max(.001,end-left),h/max(.001,bottom-top));
    const cx=max(x-left*focal,min(anchor[0],x+w-end*focal));
    const cy=max(y-top*focal,min(anchor[1],y+h-bottom*focal));
    return {eye,front,right,up,cx,cy,focal,point(p){
      const [u,v]=project(p);return [cx+u*focal,cy+v*focal];
    }};
  }
  const vertex=`#version 300 es
    layout(location=0) in vec3 position;
    layout(location=1) in vec3 normal;
    layout(location=2) in vec4 material;
    uniform vec3 eye, front, rightAxis, upAxis;
    uniform vec4 lens;
    uniform mat3 basis;
    uniform vec3 offset;
    uniform float strideMax;
    out float along;
    out vec3 world, N;
    out vec4 finish;
    void main(){
      world=basis*position+offset;
      vec3 d=world-eye;
      along=float(gl_VertexID)/strideMax;
      float z=-dot(d,front);
      vec2 xy=vec2(dot(d,rightAxis),dot(d,upAxis))*lens.zw + lens.xy*z;
      gl_Position=vec4(xy,z-.2,z);
      N=basis*normal; finish=material;
    }`;
  const fragment=`#version 300 es
    precision highp float;
    in vec3 world, N;
    in vec4 finish;
    uniform vec3 eye, sun;
    in float along;
    uniform vec3 pulse;
    out vec4 pixel;
    void main(){
      vec3 v=normalize(eye-world);
      vec3 n=normalize(N);
      if(dot(n,v)<0.) n=-n;
      vec3 r=reflect(-v,n);
      float f=pow(1.-clamp(dot(v,n),0.,1.),4.);
      float gloss=finish.a;
      vec3 sky=mix(vec3(1.,.76,.56),vec3(.14,.41,.66),smoothstep(0.,.8,r.y));
      vec3 reflected=mix(vec3(.055,.095,.17),sky,smoothstep(-.22,.06,r.y));
      float key=max(0.,dot(n,sun));
      float highlight=max(0.,dot(r,sun));
      vec3 light=vec3(.21,.29,.42)+(.5+.5*n.y)*vec3(.43,.47,.5)+vec3(.64,.48,.32)*key;
      vec3 color=mix(finish.rgb*light,reflected,gloss*.46+.4*f);
      color+=gloss*vec3(1.,.84,.61)*(1.8*pow(highlight,105.)+.36*pow(highlight,9.));
      color+=vec3(.64,.85,1.)*gloss*.37*exp(-abs(r.y+.25)*42.);
      if(pulse.z>0.) color=finish.rgb*(.78+.22*abs(dot(v,n)));
      if(pulse.x>0.) {
        float phase=fract(along*pulse.x-pulse.y);
        color=color*.43 + finish.rgb*pow(phase,3.) + vec3(.98)*pow(phase,14.);
      }
      pixel=vec4(color,1.);
    }`;
  function studio(width,height) {
    const surface=document.createElement("canvas");
    surface.width=width;surface.height=height;
    const gl=surface.getContext("webgl2",{antialias:true,alpha:true,depth:true});
    if(!gl)return null;
    const program=gl.createProgram();
    for(const [type,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
      const s=gl.createShader(type);
      gl.shaderSource(s,src);gl.compileShader(s);
      if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
      gl.attachShader(program,s);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);gl.enable(gl.DEPTH_TEST);
    const loc=k=>gl.getUniformLocation(program,k);
    gl.uniform3fv(loc("sun"),unit([-.65,.62,-.44]));
    const identity=[1,0,0,0,1,0,0,0,1], zero=[0,0,0];
    const basis=loc("basis"), offset=loc("offset"), pulse=loc("pulse"), stride=loc("strideMax");
    return {
      upload(mesh) {
        const vao=gl.createVertexArray();
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
        gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(mesh.data),gl.STATIC_DRAW);
        for(const [slot,count,offset] of [[0,3,0],[1,3,12],[2,4,24]]){
          gl.enableVertexAttribArray(slot);
          gl.vertexAttribPointer(slot,count,gl.FLOAT,false,40,offset);
        }
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint32Array(mesh.indices),gl.STATIC_DRAW);
        return {vao,count:mesh.indices.length};
      },
      draw(ctx,model,cam) {
        this.drawSet(ctx,[{model}],cam);
      },
      drawSet(ctx,instances,cam) {
        if(gl.isContextLost())throw Error("Atlas lost WebGL context");
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        gl.uniform3fv(loc("eye"),cam.eye);
        gl.uniform3fv(loc("front"),cam.front);
        gl.uniform3fv(loc("rightAxis"),cam.right);
        gl.uniform3fv(loc("upAxis"),cam.up);
        gl.uniform4f(loc("lens"),2*cam.cx/width-1,1-2*cam.cy/height,2*cam.focal/width,2*cam.focal/height);
        for(const item of instances) {
          gl.uniformMatrix3fv(basis,false,item.basis||identity);
          gl.uniform3fv(offset,item.offset||zero);
          gl.uniform3fv(pulse,item.pulse||zero);
          gl.uniform1f(stride,item.stride||1);
          gl.bindVertexArray(item.model.vao);
          gl.drawElements(gl.TRIANGLES,item.model.count,gl.UNSIGNED_INT,0);
        }
        ctx.drawImage(surface,0,0);
      }
    };
  }
  return {Mesh,camera,studio};
})();
