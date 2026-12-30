// Software z-buffer so the same file also opens on machines without WebGL.
function modelViewer(parts) {
  const canvas = $("model"), ctx = canvas.getContext("2d");
  const models = new Map();
  function decode(raw, Type) {
    const bin = atob(raw), bytes = new Uint8Array(bin.length);
    for (let i=0; i<bytes.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Type(bytes.buffer);
  }
  for(const [id,part] of Object.entries(parts)) {
    let verts,tri;
    if(part.mesh) {
      verts = decode(part.mesh[0],Float32Array);
      tri = decode(part.mesh[1],Uint32Array);
    } else if(part.box) {
      verts = Float32Array.from({length:24},(_,i)=>part.box[(Math.floor(i/3)>>(i%3))&1][i%3]);
      tri = [0,2,1,1,2,3,4,5,6,6,5,7,0,1,4,1,5,4,2,6,3,3,6,7,0,4,2,2,4,6,1,3,5,3,7,5];
    } else continue;
    const min = [Infinity,Infinity,Infinity],max = [-Infinity,-Infinity,-Infinity];
    for(let i=0;i<verts.length;i++) {
      const j=i%3; min[j] = Math.min(min[j],verts[i]); max[j]=Math.max(max[j],verts[i]);
    }
    models.set(id,{verts,tri,min,max,screen:new Float32Array(verts.length)});
  }
  const zero = [0,0,0];
  let view={}, only=false, zoom=1, az=-.68, el=.54, drag, task;
  function draw() {
    const {active=[],visible,points=[],offset=new Map(),limits=new Map()} = view;
    const current = [...models].filter(([id])=>(!visible || visible.has(id)) && (!only || active.includes(id)));
    const selected = active.filter(id=>models.has(id));
    $("tools").hidden = canvas.hidden = !current.length;
    $("focus").disabled = !selected.length;
    $("focus").setAttribute("aria-pressed",String(only));
    $("focus").textContent = only ? "显示全组" : "单看选中件";
    $("placeholder").hidden = !!current.length;
    if(!current.length && view.range) {
      $("placeholder").replaceChildren(view.range, Object.assign(document.createElement("p"),{textContent:"按同一刻度比较，单位为 mm。未叠加实体。"}));
      return;
    }
    if(!current.length) {
      $("placeholder").textContent = models.size ? "当前步骤没有可显示的几何。" :
        Object.values(parts).some(p=>p.unavailable) ? "STEP 不可用。请核对原文件、几何依赖与预览大小。" :
        "没有可显示的实体。可在生成报告时用 --case 指定与报告匹配的 STEP 案例。";
      return;
    }
    const min = [Infinity,Infinity,Infinity],max = [-Infinity,-Infinity,-Infinity];
    for(const [id,m] of current) {
      for(const off of [zero,...(limits.get(id)||[])]) {
        for(let i=0;i<3;i++) {
          min[i]=Math.min(min[i],m.min[i]+off[i]); max[i]=Math.max(max[i],m.max[i]+off[i]);
        }
      }
    }
    const center = min.map((v,i)=>(v+max[i])*.5);
    const ratio = drag ? .8 : Math.min(devicePixelRatio*1.4,2,1300/canvas.clientWidth);
    const w=canvas.width=Math.max(1,Math.floor(canvas.clientWidth*ratio));
    const h=canvas.height=Math.max(1,Math.floor(canvas.clientHeight*ratio));
    const ca=Math.cos(az),sa=Math.sin(az),ce=Math.cos(el),se=Math.sin(el);
    const dims = max.map((v,i)=>v-min[i]);
    const size = Math.max(.001, Math.hypot(...dims));
    const scale = zoom*.91*Math.min(w/size,h/Math.max(size*.55,Math.hypot(dims[0],dims[1])*.52+dims[2]*.86));
    const frame=ctx.createImageData(w,h), pixels=frame.data;
    const depth=new Float32Array(w*h).fill(-Infinity);
    function project(p,off,out) {
      for(let i=0;i<p.length;i+=3) {
        const x=p[i]+off[0]-center[0],y=p[i+1]+off[1]-center[1],z=p[i+2]+off[2]-center[2];
        const d=-sa*x+ca*y;
        out[i] = w/2+scale*(ca*x+sa*y);
        out[i+1] = h/2-scale*(d*se+z*ce);
        out[i+2] = scale*(-d*ce+z*se);
      }
      return out;
    }
    for(const [id,{verts,tri,screen:p}] of current) {
      project(verts,offset.get(id)||zero,p);
      const color = !selected.length || active.includes(id) ? [33,99,195] : [145,166,192];
      for(let i=0;i<tri.length;i+=3) {
        const a=3*tri[i],b=3*tri[i+1],c=3*tri[i+2];
        const x=p[a], y=p[a+1], z=p[a+2];
        const ux=p[b]-x,uy=p[b+1]-y,uz=p[b+2]-z;
        const vx=p[c]-x,vy=p[c+1]-y,vz=p[c+2]-z;
        const area=ux*vy-uy*vx;
        if(Math.abs(area)<1e-6) continue;
        const x0=Math.max(0,Math.ceil(Math.min(x,p[b],p[c]))),x1=Math.min(w-1,Math.max(x,p[b],p[c]));
        const y0=Math.max(0,Math.ceil(Math.min(y,p[b+1],p[c+1]))),y1=Math.min(h-1,Math.max(y,p[b+1],p[c+1]));
        const nx=(uy*vz-uz*vy)/area, ny=(uz*vx-ux*vz)/area;
        const light=.72+.46*(-.42*nx-.75*ny+.45)/Math.sqrt(nx*nx+ny*ny+1);
        for(let j=y0;j<=y1;j++) {
          for(let k=x0;k<=x1;k++) {
            const u=((k-x)*vy-(j-y)*vx)/area,v=((j-y)*ux-(k-x)*uy)/area;
            if(u<0 || v<0 || u+v>1) continue;
            const idx=j*w+k, val=z+u*uz+v*vz;
            if(val<=depth[idx]) continue;
            depth[idx]=val;
            const t=idx*4;
            pixels[t]=color[0]*light; pixels[t+1]=color[1]*light; pixels[t+2]=color[2]*light; pixels[t+3]=255;
          }
        }
      }
    }
    ctx.putImageData(frame,0,0);
    for(const {part,center:pt} of points) {
      if(!current.some(([id])=>id===part)) continue;
      const [x,y]=project(pt,zero,[]);
      ctx.beginPath();ctx.arc(x,y,7*ratio,0,2*Math.PI);
      ctx.strokeStyle="#fff";ctx.lineWidth=5*ratio;ctx.stroke();
      ctx.strokeStyle="#db480d";ctx.lineWidth=3*ratio;ctx.stroke();
    }
  }
  function redraw() {
    cancelAnimationFrame(task); task=requestAnimationFrame(draw);
  }
  function magnify(f){ zoom=Math.max(.4,Math.min(8,zoom*f)); redraw(); }
  $("focus").onclick=()=>{only=!only;zoom=1;redraw()};
  $("reset").onclick=()=>{az=-.68;el=.54;only=false;zoom=1;redraw()};
  $("smaller").onclick=()=>magnify(.8);
  $("bigger").onclick=()=>magnify(1.25);
  canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId); drag=[e.clientX,e.clientY]};
  canvas.onpointermove=e=>{
    if(!drag)return;
    az+=(e.clientX-drag[0])*.012; el+=(e.clientY-drag[1])*.012; drag=[e.clientX,e.clientY]; redraw();
  };
  canvas.onlostpointercapture=()=>{drag=null; redraw()};
  canvas.onkeydown=e=>{
    if(!["ArrowUp","ArrowDown","ArrowRight","ArrowLeft","+","-","="].includes(e.key))return;
    e.preventDefault();
    if(e.key==="ArrowUp") el-=.13;
    else if(e.key==="ArrowDown") el+=.13;
    else if(e.key==="ArrowRight") az+=.13;
    else if(e.key==="ArrowLeft") az-=.13;
    else magnify(e.key==="-"?.8:1.25);
    redraw();
  };
  new ResizeObserver(redraw).observe($("scene"));
  return next=>{
    if(!next.offset) { only=false;zoom=1; }
    view=next;
    redraw();
  };
}
