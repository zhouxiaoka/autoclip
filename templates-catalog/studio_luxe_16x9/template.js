(() => {
  'use strict';
  const tech=false;
  const $=s=>document.querySelector(s);
  const header=$('header'),headline=$('h1'),label=$('small'),shade=$('#shade');
  const cap=$('#cap'),lead=$('#lead'),sub=$('#sub');
  const text=s=>typeof s==='string'?s.trim():'';
  const cjk=s=>/[\u3000-\u9fff]/.test(s);
  const ease=x=>1-(1-Math.min(1,Math.max(0,x)))**3;
  const join=a=>a.filter(Boolean).join(' ').replace(/([，。、？！《》]) +(?=[\u3000-\u9fff《])/g,'$1').replace(/([\u3000-\u9fff]) +(?=[\u3000-\u9fff])/g,'$1').replace(/ +([,.!?，。？！])/g,'').trim();
  let d,title,kicker,cues,only,boxes=[],last;
  function fit(el,w,px){
    el.style.fontSize=px+'px';
    if(el.scrollWidth>w) el.style.fontSize=Math.max(18,Math.floor(w*px/el.scrollWidth))+'px';
  }
  function box(el,slot,kind) {
    const r=el.getBoundingClientRect(),x=Math.floor(r.left),y=Math.floor(r.top);
    return {slot,kind,x,y,w:Math.ceil(r.right)-x,h:Math.ceil(r.bottom)-y};
  }
  function overlaps(a,b) {
    return a.x<b.x+b.w&&a.y<b.y+b.h&&a.x+a.w>b.x&&a.y+a.h>b.y;
  }
  function focus(value,hl){
    lead.textContent='';
    const number=tech && !cap.classList.contains("beat") && value.match(/\b\d+(?:[.,:]\d+)*(?:%|x|s|k|M)?/);
    const weak=/^(interesting|reason|things|using|that.s|because|didn.t|back|need|below|using|more|down|idea|much|we|some|what|where|我们是|这个|這個|然后|然後|如果|就是|到底|真的|什麼|什么|你會|開始|開始的|所以|開始在|我們|我們的|這樣子|大家|其实|其實|這樣|一样|發現|就會|一直|之後|你就|的話|開始研究|很多)$/i;
    const key=number?number[0]:weak.test(text(hl)) || (!cjk(text(hl)) && text(hl).length<5)?'':text(hl);
    const i=key && key.length<value.length?value.toLowerCase().indexOf(key.toLowerCase()):-1;
    if(i<0){lead.textContent=value;return;}
    const em=document.createElement('em');em.textContent=value.slice(i,i+key.length);
    if(number)em.className='num';
    lead.append(value.slice(0,i),em,value.slice(i+key.length));
  }
  function subtitle(c,safe,protect,zones){
    const [x,y,w,h]=safe;
    const k=JSON.stringify([c,safe,protect,zones,document.fonts.status]);
    if(k===last){window.layoutWarning=cap.dataset.warn;return;}
    last=k;
    cap.hidden=false;
    lead.className=cjk(c.a)?'cjk':'';
    cap.className=protect?'protect':''; focus(c.a,c.hl);
    sub.textContent=c.b;
    cap.style.maxWidth=Math.min(w,protect?w:tech?1520:1480)+'px';
    cap.style.left=cap.style.top='0px';
    const room=protect?Math.min(h,172):only?h:Math.min(h,c.start<2?235:c.a.length>80?309:215);
    for(const limit of [room, Math.min(h,protect?h:326)])for(let size=protect||only?(tech?50:56):tech?61:(cjk(c.a)?61:76); size>=34;size-=2){
      cap.style.fontSize=size+'px';
      const cw=cap.offsetWidth,ch=cap.offsetHeight;
      const cx=Math.round(x+(w-cw)/2);
      const bottom=Math.floor(y+h-ch);
      const candidates=[bottom,Math.ceil(y),...zones.flatMap(r=>[Math.floor(r.y-ch-12),Math.ceil(r.y+r.h+12)])];
      const cy=candidates.find(top=>top>=y&&top+ch<=y+h&&!zones.some(r=>overlaps({x:cx,y:top,w:cw,h:ch},r)));
      cap.style.left=cx+'px';cap.style.top=(cy??bottom)+'px';
      if(cy!=null && cw<=w && ch<=limit && cap.scrollHeight<=ch && cap.scrollWidth<=cw){
        cap.dataset.warn='';return;
      }
    }
    window.layoutWarning=cap.dataset.warn='insufficient_safe_area';
  }
    let titleParts=[];
  const haze=$('#mist'),ink=$('#ink');
  function reveal(t,ceiling) {
    if(!title||t<0||t>=2||ceiling<688)return '';
    const f=Math.floor(6*t+1e-5),p=f/6;
    const zh=cjk(title);
    let lines=titleParts.slice();
    if(lines.length===1){
      const words=title.split(/\s+/);
      if(words.length>1){
        let k=1;
        for(let j=2;j<words.length;j++)
          if(Math.abs(words.slice(0,j).join(' ').length-title.length/2)<Math.abs(words.slice(0,k).join(' ').length-title.length/2))k=j;
        lines=[words.slice(0,k).join(' '),words.slice(k).join(' ')];
      }else if(zh&&title.length>5)lines=[title.slice(0,Math.floor(title.length/2)),title.slice(Math.floor(title.length/2))];
    }
    const guest=d.guest?.name||d.speakers?.find(s=>s.name)?.name;
    header.hidden=false;
    const position=margin(0,Math.min(2,d.T||2),610,false);
    if(!position&&shots().length){header.hidden=true;return '';}
    const across=!position;
    header.style.cssText=across?'left:405px;top:602px;width:1110px;height:171px;padding:10px 25px;align-items:center;':'';
    if(across){
      lines=[title];
      if(ceiling<790){header.hidden=true;return '';}
    }else if(position==='right'){
      header.style.left='auto';header.style.right='48px';
    }
    headline.className=zh?'cn':'';
    headline.replaceChildren(...lines.map(line=>{const n=document.createElement('span');n.textContent=line;return n}));
    label.textContent=!across&&guest&&text(guest)!==title?text(guest):'';
    fit(label,470,28);
    fit(headline,across?920:490,across?106:zh?116:tech?140:185);
    if(headline.offsetHeight>372)headline.style.fontSize=Math.floor(parseFloat(headline.style.fontSize)*372/headline.offsetHeight)+'px';
    const fade=1-ease((p-1.6)/.49);
    header.style.opacity=fade;
    const ctx=haze.getContext('2d'),w=haze.width=header.clientWidth,h=haze.height=header.clientHeight;
    const fog=ctx.createRadialGradient(w*.45,h*.54,12,w*.45,h*.54,w*.55);
    fog.addColorStop(0,tech?'#00122278':'#220e0677');fog.addColorStop(1,'transparent');
    ctx.fillStyle=fog;ctx.fillRect(0,0,w,h);
    const a=ease((p+.04)/1.32);
    if(tech){
      const x=w*(a*1.15-.12);
      for(let i=0;i<58;i++){
        const y=h*(.08+i*.0145),r=25+135*Math.pow(Math.sin(i*74),6);
        const g=ctx.createLinearGradient(x-r,0,x+8,0);
        g.addColorStop(0,'transparent');g.addColorStop(.86,i%3?'#37bfed69':'#48c9aa80');g.addColorStop(1,'#dffffe00');
        ctx.fillStyle=g;ctx.fillRect(x-r,y,r+8,1+i%3);
      }
    }else{
      ctx.save();ctx.translate(w*(a*1.2-.18),h*.58);ctx.rotate(.31);ctx.scale(.48,1);
      const g=ctx.createRadialGradient(0,0,1,0,0,410);
      g.addColorStop(0,'#fff7d777');g.addColorStop(.18,'#ef985155');g.addColorStop(.6,'#ee52131a');g.addColorStop(1,'transparent');
      ctx.fillStyle=g;ctx.fillRect(-410,-410,820,820);ctx.restore();
    }
    [...headline.children].forEach((n,i)=>{
      const v=ease((p+.075-i*.2)/1.03);
      n.style.opacity=Math.min(1,2*v);
      n.style.transform=tech?'translateX('+(-28*(1-v))+'px)':'translateY('+((1-v)*36)+'px) skewX('+(-6*(1-v))+'deg)';
      if(tech)n.style.clipPath='inset(-20% '+(100-110*v)+'% -22% -8%)';
      else if(v<1)n.style.filter='blur('+(11*(1-v))+'px)';
    });
    label.style.opacity=ease((p-.42)/.7);
    if(position){diffuse(header,position);veil.style.opacity=fade*.88;}
    return [f,position];
  }

  function choose(c) {
    // Only a spoken phrase can take the place of the subtitles. Never draw the outline as text.
    if(!c||!c.a||c.start<3||c.end-c.start<.9)return false;
    const medium=c.a.match(/\b\d[\d.,]*(?:\s?(?:million|billion|thousand|%|k|ms|km|GB))?/i);
    if(tech&&medium&&medium[0].length>=2&&c.a.length<=72&&!cjk(c.a))return medium[0];
    const beats=d.narrative_beats?.beats||[];
    const b=beats.find(b=>c.start+.09>=b.start_sec&&c.start+.09<b.end_sec&&text(b.label)&&!/^[_ A-Z0-9]+$/.test(b.label));
    if(!b||!c.hl||!c.a.includes(c.hl)||c.a.length>(cjk(c.a)?19:53))return false;
    if(cjk(c.a))return c.hl.length>=2&&/^(answer|takeaway|quote|effect|layer|question)$/.test(b.kind)?true:false;
    return c.hl.length>=5&&/^(step|answer|quote|layer|effect|question|takeaway)$/.test(b.kind);
  }
  // All output rectangles are CSS pixels. Solver subject_union uses normalized edges.
  function rect(v) {
    if(!v)return null;
    const x=v.left??v.x??v[0], y=v.top??v.y??v[1]??0;
    const w=v.w??v.width??v[2]??(v.right-x), h=v.h??v.height??v[3]??((v.bottom??1)-y);
    if(![x,y,w,h].every(Number.isFinite)||Math.min(x,y)<0||Math.min(w,h)<=0)return null;
    const normal=Math.max(x,y,w,h)<=1.001;
    const sx=normal?1920:1,sy=normal?1080:1;
    if((x+w)*sx>1920.1||(y+h)*sy>1080.1)return null;
    return {x:x*sx,y:y*sy,w:w*sx,h:h*sy};
  }
  function interval(s){
    const fps=d.fps||30;
    return [s.shot_start??s.t0??s.start/fps,s.shot_end??s.t1??s.end/fps];
  }
  function shots(){
    return d.shot_states?.length?d.shot_states:d.shots?.length?d.shots:(d.face_box||d.faces||d.face_boxes?[{...d,shot_start:0,shot_end:Infinity}]:[]);
  }
  function subjects(s){
    const many=s.faces?.length?s.faces:s.face_boxes;
    const one=s.face_box||s.face_bbox||s.subject_union;
    return many?.length?many.map(f=>rect(f.bbox||f.box||f)):one?[rect(one)]:[];
  }
  const guarded=s=>s.manual||s.protection_known===false||s.protected_regions?.length||
    /^(demo|demo_slide|slide|screen_recording|screen|ppt|code|chart)$/.test(s.narrative_role);
  // Keep one anchor throughout a sentence, including cut boundaries and detector gaps.
  function margin(start,end,width,preferRight){
    const rows=shots().filter(s=>{const [a,b]=interval(s);return a<end-.0005&&b>start+.0005});
    let left=1920,right=1920,covered=start;
    if((d.composition||[]).some(h=>h.t0<end&&h.t1>start&&(h.band||h.clear||h.mode==='fit')))return '';
    for(const s of rows){
      const [a,b]=interval(s),people=subjects(s);
      if(a>covered+.001||guarded(s)||people.length!==1||!people[0]||
        (s.person_count!=null&&!['solo',1,'1'].includes(s.person_count))||s.face_count>1)return '';
      covered=Math.max(covered,b);
      const person=people[0];
      left=Math.min(left,person.x);
      right=Math.min(right,1920-person.x-person.w);
    }
    if(!rows.length||covered<end-.001)return '';
    const need=width+102;
    if(Math.max(left,right)<need)return '';
    if(Math.min(left,right)>=need&&Math.abs(left-right)<120)return preferRight?'right':'left';
    return left>right?'left':'right';
  }
  const veil=$('#veil');
  function diffuse(el,side){
    const r=el.getBoundingClientRect();
    const x=side==='left'?0:Math.floor(r.left-112);
    const right=side==='left'?Math.ceil(r.right+112):1920;
    const top=Math.max(0,Math.floor(r.top-135));
    veil.hidden=false;
    veil.className=side;
    veil.style.cssText='left:'+x+'px;top:'+top+'px;width:'+(right-x)+'px;height:'+(Math.min(1080,Math.ceil(r.bottom+135))-top)+'px';
  }
  function compose(c,t,choice){
    const cn=cjk(c.a),num=typeof choice==='string';
    cap.hidden=false;cap.className='beat'+(num?' numeric':'');
    lead.className=cn?'cjk':'';
    focus(c.a,num?choice:c.hl);
    const m=lead.querySelector('em');
    if(!m)return false;
    if(!cn){
      const tail=m.nextSibling;
      if(tail&&!/[\p{L}\p{N}]/u.test(tail.textContent)){m.append(tail.textContent);tail.remove()}
    }
    sub.textContent=c.b;
    const width=cn?1500:tech?531:598;
    cap.style.maxWidth=width+'px';
    let size=cn?70:num?49:tech?65:83;
    for(;size>=41;size-=2){
      cap.style.fontSize=size+'px';
      if(cap.offsetHeight<=(cn?300:514)&&cap.scrollWidth<=width&&m.offsetHeight<=size*(num?2.58:2.88) && m.scrollWidth<=width-60)break;
    }
    if(size<41)return false;
    const side=cn?'':margin(c.start,c.end,cap.offsetWidth,tech);
    if(!cn&&!side)return false;
    if(side)cap.classList.add(side);
    cap.style.left=(cn?Math.floor((1920-cap.offsetWidth)/2):side==='right'?1863-cap.offsetWidth:62)+'px';
    cap.style.top=(cn?1006-cap.offsetHeight:Math.max(118,Math.round((tech?317:392)-cap.offsetHeight*.50)))+'px';
    const phase=Math.min(6,Math.floor((t-c.start)*6+1e-5));
    const g=ease((phase+.1)/5),r=m.getBoundingClientRect(),b=cap.getBoundingClientRect();
    const lastLine=document.createRange();
    lastLine.selectNodeContents(m);
    const span=Array.from(lastLine.getClientRects()).at(-1)||r;
    const x=Math.max(0,Math.floor(span.left-b.left)-14),y=Math.round(r.bottom-b.top)-10;
    const w=ink.width=Math.min(b.width-x,span.width+26),h=ink.height=38;
    ink.style.cssText='left:'+x+'px;top:'+y+'px';
    const ctx=ink.getContext('2d');
    if(tech){
      // A transient spectral edge travels along the spoken term, then dissolves.
      const tip=(w+96)*g-36;
      for(let j=0;j<7;j++){
        const l=tip-j*3;
        const ray=ctx.createLinearGradient(l-92,0,l,0);
        ray.addColorStop(0,'transparent');ray.addColorStop(.68,'#108bff55');ray.addColorStop(1,'#aafff2');
        ctx.fillStyle=ray;ctx.fillRect(l-92,3+2*j,92,1.4);
      }
      m.style.textShadow='0 0 '+Math.round(6+14*g)+'px rgba(49,246,210,'+(.51*(1-g))+'),0 2px 6px #000b';
    }else{
      ctx.beginPath();ctx.moveTo(5,23);ctx.bezierCurveTo(w*.19,7,w*.81,2,w-3,10);
      ctx.bezierCurveTo(w*.7,6,w*.2,10,5,23);ctx.closePath();
      ctx.clip();ctx.fillStyle='#ffd5a6';ctx.fillRect(0,0,w*g,38);
    }
    if(side)diffuse(cap,side);
    return ['phrase',phase,side];
  }
  window.setData=input=>{
    d=input||{};only=d.automotion?.mode==='caption_only';last=null;
    title=(d.title_lines||[]).map(v=>text(Array.isArray(v)?v[0]:v)).join(' ')||text(d.hook?.text)||text(d.topic);
    kicker=text(d.kicker);
    titleParts=(d.title_lines||[]).map(v=>text(Array.isArray(v)?v[0]:v)).filter(Boolean).slice(0,2);
    if(!titleParts.length&&title)titleParts=[title];

    const fps=d.fps||30;
    cues=d.moments?.length?d.moments.map(m=>{
      const a=join((m.zh||[]).map(z=>z.s)),b=join((m.en||[]).map(e=>e.w));
      return {start:m.t0,end:m.t1,a:a||b,b:a&&a!==b?b:'',hl:m.zh?.find(z=>z.hl)?.hl};
    }):(d.words||[]).map(m=>({start:m.start_frame/fps,end:m.end_frame/fps,a:text(m.text),b:text(m.original),hl:m.emphasis}));
    cap.hidden=header.hidden=shade.hidden=true;boxes=[];
    // A synchronous warmup can lay out a fallback font before the first capture.
    // Invalidate that geometry after our local faces load, including legacy hosts.
    return Promise.all(Array.from(document.fonts,face=>face.load()))
      .then(()=>document.fonts.ready).then(()=>{last=null;});
  };
  window.renderFrame=t=>{
    const c=d.caption_enabled===false||['none','off'].includes(d.subtitle_mode)?null:cues.find(q=>q.start<=t+1e-7&&q.end>t+1e-7);
    const shot=shots().find(s=>{const [a,b]=interval(s);return a<=t&&t<b});
    const hold=(d.composition||[]).find(a=>a.t0<=t&&t<a.t1);
    const zones=only?[]:(shot?.protected_regions||[]).map(rect).filter(Boolean);
    if(!only&&hold?.band)zones.push({x:0,y:1080*hold.band[0],w:1920,h:1080*(hold.band[1]-hold.band[0])});
    const protect=!only&&!!(hold?.mode==='fit'||hold?.clear||zones.length||(shot&&guarded(shot))||d.is_demo);
    const r=only&&d.automotion.caption_safe_rect;
    let safe=only?[110,802,1700,230]:[100,604,1720,400];
    if(r){
      if(![r.x,r.y,r.w,r.h].every(Number.isFinite)||r.x<0||r.y<0||r.w<=0||r.h<=0||r.x+r.w>1.00001||r.y+r.h>1.00001)throw RangeError('Invalid caption_safe_rect');
      safe=[Math.ceil(r.x*1920),Math.ceil(r.y*1080),Math.floor(r.w*1920)-2,Math.floor(r.h*1080)-2];
    } else if(protect){
      const band=hold?.clear||[.54,.74];
      safe=[110,Math.ceil(band[0]*1080)+5,1700,Math.floor((band[1]-band[0])*1080)-10];
      if(!hold?.clear&&zones.length)safe=[110,56,1700,948];
    }
    veil.hidden=true;
    header.hidden=shade.hidden=true;cap.hidden=!(c&&c.a);
    boxes=[];window.layoutWarning='';

    let key='',side=false;
    if(!cap.hidden){
      const choice=!only&&!protect&&choose(c);
      if(choice){
        key=compose(c,t,choice);side=!!key;last=null;
      }
      if(!side){ink.width=0;ink.height=0;subtitle(c,safe,protect,zones);}
      boxes.push(box(cap,side?'beat':'cap','caption'));
    }else last=null;
    if(!only&&!protect){
      if(!side)key=reveal(t,boxes[0]?.y??1020);
      if(!header.hidden)boxes.push(box(header,'hook','title'));
      if(!cap.hidden&&(!side||cjk(c.a))){
        shade.hidden=false;boxes.push(box(shade,'shade','decoration'));
      }
    }
    if(!veil.hidden)boxes.push(box(veil,'veil','decoration'));
    return (only?'caption_only|':'')+JSON.stringify([key,c,boxes,protect]);
  };
  window.occupiedRects=()=>boxes.map(a=>({...a}));
})();
