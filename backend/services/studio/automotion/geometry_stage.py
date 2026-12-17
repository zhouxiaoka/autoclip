"""Fixed 3D drawing primitives. Only validated numeric uniforms reach the GPU."""

from math import cos, pi, sin

from PIL import Image, ImageFilter

from ._native import gl, np
from .profile_mesh import custom_mesh

V = """#version 330
uniform mat4 m,vp;
in vec3 pos,n;
out vec3 pt,normal,uv;
void main(){uv=pos;pt=(m*vec4(pos,1.)).xyz;normal=transpose(inverse(mat3(m)))*n;gl_Position=vp*vec4(pt,1.);}
"""
F = """#version 330
in vec3 pt,normal,uv;
uniform vec3 eye,key,col,ambient;
uniform int f;
uniform mat4 sun;
uniform sampler2DShadow shadowMap;
float visibility(vec3 normal, vec3 light){
    vec3 q=(sun*vec4(pt,1.)).xyz*.5+.5;
    if(any(greaterThan(abs(q-.5),vec3(.49)))) return 1.;
    q.z-=.001+.002*(1.-max(0.,dot(normal,light)));
    float sum=0.;
    for(int i=-1;i<=1;++i)for(int j=-1;j<=1;++j)
        sum+=texture(shadowMap,q+vec3(vec2(i,j)*.0016,0));
    return sum/9.;
}
out vec4 outc;
float rand(vec3 p){p=fract(p*.1031);p+=dot(p,p.yzx+33.33);return fract((p.x+p.y)*p.z);}
void main(){
vec3 n=normalize(normal),v=normalize(eye-pt),l=normalize(key-pt*.23);
if(dot(n,v)<0.)n=-n;
vec3 r=reflect(-v,n);
float grain=rand(floor(uv*260.))-.5;
float rough=f==0?.32:f==1?.12:.54;
vec3 c=col;
float lit=visibility(n,l);
// Stable, object-space microstructure and a broad overhead reflection.
float brushed=sin(uv.y*570.+1.2*sin(uv.x*9.));
float sky=smoothstep(-.25,.75,r.y);
if(f==0)c*=.98+.02*brushed+.025*grain;
if(f==2)c*=.98+.02*grain;
if(f==3)c*=.86+.14*sin(170.*uv.x+sin(7.*uv.y)*4.+sin(uv.z*37.)+grain*.5);
if(f==4)c*=.9+.17*grain+.065*sin(uv.y*32.+sin(uv.x*10.)+sin(uv.z*20.));
float fres=pow(1.-max(0.,dot(n,v)),3.);
float shine=pow(max(dot(normalize(l+v),n),0.),10./rough);
float band=smoothstep(.74,.99,dot(r,normalize(vec3(-1.,.8,-.45))))+.65*smoothstep(.92,.99,r.x);
float diff=max(dot(n,l),0.);
vec3 tint=mix(vec3(1.),c,f==0?.76:.13);
vec3 rgb=c*(.28+.76*diff+.09*n.y)+ambient*.12+tint*(shine*.77+band*.5+fres*.32)*(f==6?.18:1.);
if(f==0)rgb+=c*(.16*cos(9.*r.y)+.17*r.y);
if(f==5)rgb=c*1.38+vec3(.09);
// Long soft boxes and a narrow warm kicker provide scale cues as the camera arcs.
float az=r.x+.18*pt.x+.11*pt.y+.24*r.y;
float strip=1.-smoothstep(.035,.21,abs(az+.57));
float kick=1.-smoothstep(.008,.065,abs(az-.72));
vec3 studio=vec3(.65,.86,1.)*strip+vec3(1.,.7,.43)*kick;
if(f==0)rgb+=studio*(.24+.45*fres);
if(f!=5){
    rgb*=.58+.42*lit;
    rgb+=vec3(.55,.72,1.)*(.12*sky+.24*fres)*(.55+.45*lit);
    if(f==0)rgb+=c*sky*.18+studio*.09;
    // Soft shoulder to keep bright bevels from clipping.
    vec3 peak=max(vec3(0.),rgb-.77);
    rgb=rgb-peak+peak/(1.+4.*peak);
}
float alpha=1.;
if(f==1){
    alpha=.31+.62*fres+.26*max(strip,kick);
    rgb=mix(c,vec3(.75,.97,1.),fres)+studio*.7+shine;
}
outc=vec4(rgb+grain*.023,min(1.,alpha));
}
"""


def mesh(kind):
    verts = []

    def surface(p, n):
        a = np.concatenate([p * 0.5, n], 2)
        for i, j in [(0, 0), (1, 0), (0, 1), (1, 0), (1, 1), (0, 1)]:
            verts.append(
                a[i : i + a.shape[0] - 1, j : j + a.shape[1] - 1].reshape(-1, 6)
            )

    if kind == "box":
        u, v = np.meshgrid(
            [-1, -0.98, -0.94, -0.91, 0.91, 0.94, 0.98, 1],
            [-1, -0.98, -0.94, -0.91, 0.91, 0.94, 0.98, 1],
        )
        for axis in range(3):
            for s in [-1, 1]:
                p = np.roll(np.stack([u, v, u * 0 + s], 2), axis, 2)
                q = p.clip(-0.91, 0.91)
                n = (p - q) / np.linalg.norm(p - q, axis=2, keepdims=True)
                surface(q + n * 0.09, n)
    else:

        def revolve(profile):
            a = np.linspace(0, 2 * pi, 57)[None, :]
            r, y, h, b = np.array(profile).T[:, :, None]

            def xyz(x, z):
                return np.stack([x * np.cos(a), z + 0 * a, x * np.sin(a)], 2)

            surface(xyz(r, y), xyz(h, b))

        if kind == "sphere":
            revolve(
                [
                    (cos(t), sin(t), cos(t), sin(t))
                    for t in np.linspace(-pi / 2, pi / 2, 33)
                ]
            )
        elif kind == "ring":
            revolve(
                [
                    (0.81 + 0.19 * cos(t), sin(t), cos(t), 0.19 * sin(t))
                    for t in np.linspace(0, 2 * pi, 25)
                ]
            )
        else:
            a = 0.001 if kind == "cone" else 1
            b = 0.82 if kind == "pipe" else 0
            revolve([(1, -1, 1, 0), (a, 1, 1, (1 - a) / 2)])
            if b:
                revolve([(b, -1, -1, 0), (b, 1, -1, 0)])
            for s, r in [(-1, 1), (1, a)]:
                revolve([(b, s, 0, s), (r, s, 0, s)])
    return np.stack(verts, 1).astype("f4")


def col(x):
    return np.array(list(bytes.fromhex(x[1:]))) / 255


def unit(x):
    return x / max(1e-7, np.linalg.norm(x))


def mix(a, b, t):
    return np.array(a) * (1 - t) + np.array(b) * t


def ease(x):
    x = min(1, max(0, x))
    return x * x * (3 - 2 * x)


class Engine:
    def __init__(self, w):
        g = self.g = gl.create_standalone_context()
        h = self.h = round(w * 16 / 9)
        self.w = w
        self.b = g.simple_framebuffer((w, h), components=4, samples=4)
        self.f = g.simple_framebuffer((w, h), components=4)
        self.p = g.program(vertex_shader=V, fragment_shader=F)
        self.depth = g.depth_texture((1024, 1024))
        self.depth.repeat_x = self.depth.repeat_y = False
        self.shadows = g.framebuffer(depth_attachment=self.depth)
        self.shadow_program = g.program(
            vertex_shader="""#version 330
            uniform mat4 sun,m;
            in vec3 pos;
            void main(){gl_Position=sun*m*vec4(pos,1.);}
        """,
            fragment_shader="""#version 330
            void main(){}
        """,
        )
        self.casters = {
            k: g.vertex_array(
                self.shadow_program, [(g.buffer(mesh(k).tobytes()), "3f 12x", "pos")]
            )
            for k in ["box", "cylinder", "cone", "sphere", "pipe", "ring"]
        }
        self.va = {
            k: g.vertex_array(
                self.p, [(g.buffer(mesh(k).tobytes()), "3f 3f", "pos", "n")]
            )
            for k in ["box", "cylinder", "cone", "sphere", "pipe", "ring"]
        }
        y, x = np.mgrid[-1 : 1 : h * 1j, -1 : 1 : w * 1j]
        self.grad = np.exp(-x * x * 0.8 - (y + 0.26) ** 2 * 2.6)[:, :, None].astype("f")

    def _geometry(self, part):
        kind = part["shape"]
        if kind not in ("loft", "sweep"):
            return kind
        profile = part.get("sections") or part["path"]
        key = (kind, part.get("power"), part.get("radius"), tuple(map(tuple, profile)))
        if key not in self.va:
            buf = self.g.buffer(custom_mesh(part).tobytes())
            self.va[key] = self.g.vertex_array(self.p, [(buf, "3f 3f", "pos", "n")])
            self.casters[key] = self.g.vertex_array(
                self.shadow_program, [(buf, "3f 12x", "pos")]
            )
        return key

    def draw(self, d, s, t):
        p = self.p
        self.b.use()
        self.g.enable(gl.DEPTH_TEST)
        self.b.clear(0, 0, 0, 0)
        u = (t - s["in"]) / (s["out"] - s["in"])
        self.g.disable(gl.BLEND)
        if "via" in s:
            a, b = s["camera"]
            eye = (
                mix(a, s["via"], ease(u * 2))
                if u < 0.5
                else mix(s["via"], b, ease(u * 2 - 1))
            )
        else:
            eye = mix(*s["camera"], ease(u))
        z = unit(eye - s["target"])
        x = unit(np.cross([0, 1, 0] if abs(z[1]) < 0.99 else [0, 0, 1], z))
        y = np.cross(z, x)
        v = np.eye(4)
        v[:3, :3] = np.stack([x, y, z])
        v[:3, 3] = -v[:3, :3] @ eye
        # Off-axis lens keeps the target at 37.5% height, between title and captions.
        proj = np.array(
            [[2.6, 0, 0, 0], [0, 1.4625, -0.25, 0], [0, 0, -1.001, -0.1], [0, 0, -1, 0]]
        )
        p["vp"].write((proj @ v).T.astype("f").tobytes())
        p["eye"].value = tuple(eye)
        p["key"].value = tuple(d["light"])
        p["ambient"].value = tuple(col(d["base"]))

        # Fill the depth buffer with opaque parts first. Blend distant panes first.
        def depth(part):
            if part.get("finish") != "glass":
                return float("-inf")
            progress = ease(
                (u - part.get("delay", 0))
                / (part.get("stop", 1) - part.get("delay", 0))
            )
            center = mix(part["pos"], part.get("to", part["pos"]), progress)
            return -float(np.dot(eye - center, z))

        instances = []
        for a in sorted(s["objects"], key=depth):
            q = ease(
                (u - a.get("delay", 0))
                / max(0.001, a.get("stop", 1) - a.get("delay", 0))
            )

            def at(k, j, a=a, q=q):
                b = a.get(k, [0] * 3)
                return mix(b, a.get(j, b), q)

            m = np.eye(4)
            m[:3, :3] = np.diag(at("size", "grow").clip(0.001, 100))
            for i, r in enumerate(np.radians(at("rot", "turn"))):
                R = np.roll(
                    np.array([[1, 0, 0], [0, cos(r), -sin(r)], [0, sin(r), cos(r)]]),
                    (i, i),
                    (0, 1),
                )
                m[:3, :3] = R @ m[:3, :3]
            for i in range(int(a.get("count", 1))):
                m[:3, 3] = at("pos", "to") + i * np.array(a.get("step", [0] * 3))
                instances.append((a, m.T.astype("f").tobytes()))

        # Fixed target-space light frustum avoids shadows swimming with camera.
        direction = unit(np.asarray(d["light"], dtype=float))
        if not direction.any():
            direction = np.array([0.0, 1.0, 0.0])
        side = unit(
            np.cross([0, 1, 0] if abs(direction[1]) < 0.99 else [0, 0, 1], direction)
        )
        sun = np.eye(4)
        sun[:3, :3] = np.stack(
            [side / 4, np.cross(direction, side) / 4, -direction / 7]
        )
        sun[:3, 3] = -sun[:3, :3] @ s["target"]
        transform = sun.T.astype("f").tobytes()
        self.shadows.use()
        self.shadows.clear(depth=1.0)
        self.shadow_program["sun"].write(transform)
        for a, model in instances:
            if a.get("finish") not in ("glass", "light"):
                self.shadow_program["m"].write(model)
                self.casters[self._geometry(a)].render()
        self.b.use()
        self.depth.use(0)
        p["shadowMap"].value = 0
        p["sun"].write(transform)
        for a, model in instances:
            if a.get("finish") == "glass":
                self.g.enable(gl.BLEND)
                self.g.blend_func = (
                    gl.SRC_ALPHA,
                    gl.ONE_MINUS_SRC_ALPHA,
                    gl.ONE,
                    gl.ONE_MINUS_SRC_ALPHA,
                )
            p["col"].value = tuple(col(a["color"]))
            p["f"].value = {
                "metal": 0,
                "glass": 1,
                "wood": 3,
                "stone": 4,
                "light": 5,
                "rubber": 6,
            }.get(a.get("finish"), 2)
            p["m"].write(model)
            self.va[self._geometry(a)].render()
        self.g.copy_framebuffer(self.f, self.b)
        pix = np.frombuffer(self.f.read(components=4), np.uint8).reshape(
            self.h, self.w, 4
        )[::-1]
        plate = (col(d["base"]) * 185 + 23) * (0.47 + 0.79 * self.grad)
        alpha = pix[:, :, 3:] / 255
        sm = (
            Image.fromarray(pix[:, :, 3])
            .resize((45, 80))
            .filter(ImageFilter.GaussianBlur(3))
        )
        shadow = np.asarray(sm.resize((self.w, self.h)), dtype="f") / 255
        plate *= 1 - 0.48 * np.roll(shadow, self.h // 40, 0)[:, :, None]
        image = Image.fromarray(
            (pix[:, :, :3] + (1 - alpha) * plate).clip(0, 255).astype("uint8")
        )
        return image

    def close(self):
        self.g.release()
