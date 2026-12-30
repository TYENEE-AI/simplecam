"""Write a self-contained, network-free contact viewer. Geometry is for display only."""
import base64,json
from pathlib import Path
import numpy as np
from .common import digest,require
from .witnesses import home


def mesh(shape):
    verts,faces=shape.tessellate(.01,.18)
    pts=np.asarray([tuple(v)for v in verts],dtype='<f4')
    tri=np.asarray(faces,dtype='<u4')
    require(len(pts) and len(tri) and np.isfinite(pts).all(),'invalid display tessellation')
    return [base64.b64encode(a.tobytes()).decode('ascii')for a in (pts,tri)]


def write(case,ctx,contacts,path):
    data=dict(project=case['project'],revision=case.get('revision'),source=digest(contacts),
              meshes=[],pairs=[],errors=[])
    cache={}
    lookup={}
    motions={m['id']:m for m in ctx['travel']['motions']}
    for row in contacts['pairs']:
        obj={k:row[k]for k in ('parts','motion','classification','intent','disposition','action',
                               'at_q','rule_id','residual_mm','witness','mapping','matched_fit_ids','error') if k in row}
        data['pairs'].append(obj)
        try:
            mid=row['motion']
            motion=motions[mid]
            obj.update(unit=motion['unit'],models=[])
            require(obj.get('witness'),obj.get('error','未定位该对的见证点'))
            for k in obj['parts']:
                if (mid,k) not in lookup:
                    _,solid=home(k,ctx,motion,cache.setdefault(mid,{}))
                    data['meshes'].append(mesh(solid))
                    lookup[mid,k]=len(data['meshes'])-1
                obj['models'].append(lookup[mid,k])
        except Exception as exc:
            obj['error']=str(exc)[:180]
            data['errors'].append(dict(pair=obj['parts'],reason=obj['error']))
    dest=Path(path)
    dest.parent.mkdir(parents=True,exist_ok=True)
    payload=json.dumps(data,allow_nan=False,ensure_ascii=True,separators=(',',':')).replace('<',r'\u003c')
    dest.write_text(PAGE.replace('__DATA__',payload),encoding='utf8')
    return dict(file=dest.name,pairs=len(data['pairs']),meshes=len(data['meshes']),errors=data['errors'],
                contacts_sha256=data['source'])


PAGE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>运动间隙复核 · SimpleCAM</title>
<style>
*{box-sizing:border-box}body{margin:0;font:15px/1.65 'Microsoft YaHei',sans-serif;background:#f4f7f8;color:#112d36}
header{display:flex;align-items:center;justify-content:space-between;padding:12px 3%;background:#122f3a;color:white;gap:16px;overflow-wrap:anywhere}header b{font:700 20px 'Segoe UI',sans-serif}
main{display:grid;grid-template-columns:minmax(0,1fr) 342px}aside{padding:24px;background:white;border-left:1px solid #d5e0e2}
#stage{height:calc(100vh - 50px);min-height:460px;position:sticky;top:0;overflow:hidden;background:#eaf1f3}
canvas,#points{width:100%;height:100%;position:absolute;inset:0}canvas{touch-action:none;cursor:grab}canvas:active{cursor:grabbing}#points{pointer-events:none}
button,select{appearance:auto;cursor:pointer;border:1px solid #b9c9ce;color:inherit;background:white;padding:7px 10px;font:inherit}select{display:block;width:100%;margin:8px 0 16px}
button[aria-pressed=true],button:hover{background:#163946;color:white}button:disabled{opacity:.4}
:focus-visible{outline:3px solid #c94c00;outline-offset:3px}
h1{font-size:22px;margin:0 0 10px}p{margin:10px 0}.buttons{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
#tools{position:absolute;left:16px;bottom:16px}#help{position:absolute;top:13px;left:18px;color:#47646e;background:#eaf1f3dd;padding:3px 8px}
#err{position:absolute;top:70px;left:16px;right:16px;color:#84270c;background:#fff3e6;padding:8px;overflow-wrap:anywhere}#err:empty{display:none}
#first,#second{display:block;border-left:5px solid #006573;padding:1px 10px;margin:10px 0;overflow-wrap:anywhere}#second{border-color:#cd5020}
dl{display:grid;grid-template-columns:1fr auto;gap:8px 6px;margin:18px 0;padding:16px 0;border-block:1px solid #d5e0e2}
dd{margin:0;text-align:right;font-weight:bold}#margin{color:#a53b17}small{font-size:13px;color:#52676f}#coords{overflow-wrap:anywhere;font:13px/1.7 Consolas,monospace;white-space:pre-wrap}
@media(max-width:810px){main{display:block}#stage{position:relative;min-height:330px;height:49vh}aside{padding:16px}header{font-size:13px}#tools{left:8px;bottom:8px}button{padding:6px 8px}#help{left:5px;top:5px;font-size:13px}}
</style>
<header><b>SimpleCAM</b><span id="project"></span></header>
<main><div id="stage"><canvas id="view" aria-label="当前两个零件的三维见证位置"></canvas><svg id="points" xmlns="http://www.w3.org/2000/svg">
<line stroke="#112d36" stroke-width="2"/><circle r="9" fill="#f2db73" stroke="#123949" stroke-width="2"/>
<circle r="4" fill="#f2db73" stroke="#123949" stroke-width="2"/></svg>
<div id="help">拖动旋转 · 滚轮缩放 · 黄色标记为两侧见证点</div><div id="err" role="status"></div>
<div class="buttons" id="tools"><button id="reset">全貌</button><button id="closeup">局部</button><button id="cut" aria-pressed="false">剖开</button><button id="minus" aria-label="缩小">−</button><button id="plus" aria-label="放大">＋</button></div></div>
<aside><h1>运动间隙复核</h1><div class="buttons"><button id="prev">上一处</button><button id="next">下一处</button><span id="count"></span></div>
<select id="list" aria-label="选择零件对"></select><b id="first"></b><b id="second"></b>
<dl><dt>驱动位置</dt><dd id="q"></dd><dt>实体距离</dt><dd id="gap"></dd><dt>预算后采样余量</dt><dd id="margin"></dd><dt>复核类别</dt><dd id="kind"></dd><dt>功能面对应项</dt><dd id="fits"></dd></dl>
<p id="action"></p><details><summary>总装坐标 · mm</summary><p id="coords"></p></details>
<p><small>仅显示当前驱动位置的两个零件。黄色标记始终可见。实体距离来自精确模型，余量沿用网格行程预算。标称螺纹和同动接触另核。剖开隐藏中心前方的几何，不改变源文件。</small></p></aside></main>
<script>
"use strict";
const data=__DATA__, $=id=>document.getElementById(id), set=(k,v)=>$(k).textContent=v,
canvas=$('view'),gl=canvas.getContext('webgl',{antialias:true,alpha:true}), list=$('list'),pairs=data.pairs;
const states={nominal_intersection:'名义交叠',mesh_only_contact:'网格接触',nominal_thread:'螺纹待核',between_samples:'段内待核',missing_inputs:'资料不全',budget_exhausted:'余量不足',bounded:'局部复查',rigid_interface:'同动接口'};
const rgb=[[.035,.47,.53],[.88,.36,.12]],dot=(a,b)=>a.reduce((v,x,i)=>v+x*b[i],0),sub=(a,b)=>a.map((x,i)=>x-b[i]),
abs=a=>Math.hypot(...a),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],
unit=a=>a.map(x=>x/(abs(a)||1));
let program,models=[],points=[],center,extent=1,zoom=1,yaw=0,pitch=0,cut=false,idx=0,cache=new Map();
function shader(type,source){
 const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s);
 if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));return s
}
function gpu(){
 program=gl.createProgram();
 gl.attachShader(program,shader(gl.VERTEX_SHADER,'attribute vec3 pos,n;uniform mat3 eye;uniform vec3 scale,offset;varying vec3 normal;varying float depth;void main(){vec3 v=eye*(pos-offset);gl_Position=vec4(scale*v,1.);normal=eye*n;depth=v.z;}'));
 gl.attachShader(program,shader(gl.FRAGMENT_SHADER,'precision mediump float;varying vec3 normal;varying float depth;uniform vec3 color;uniform bool cut;void main(){if(cut&&depth>0.)discard;float a=abs(dot(normal,normalize(vec3(-.4,.55,.82))));gl_FragColor=vec4(color*(.48+.68*a)+vec3(.11*pow(a,16.)),1.);}'));
 gl.linkProgram(program);if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error('图形程序不可用');
 gl.useProgram(program);gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL)
}
function decode(id){
 if(!cache.has(id))cache.set(id,data.meshes[id].map((s,i)=>{
  const b=Uint8Array.from(atob(s),c=>c.charCodeAt(0));return i?new Uint32Array(b.buffer):new Float32Array(b.buffer)
 }));return cache.get(id)
}
function build(id,M,color){
 const [v,f]=decode(id),p=[],a=new Float32Array(f.length*6);
 for(let i=0;i<v.length;i+=3){
  const x=M.slice(0,3).map(r=>r[0]*v[i]+r[1]*v[i+1]+r[2]*v[i+2]+r[3]);
  p.push(x);extent=Math.max(extent,abs(sub(x,center)))
 }
 for(let i=0;i<f.length;i+=3){
  const x=p[f[i]],n=unit(cross(sub(p[f[i+1]],x),sub(p[f[i+2]],x)));
  for(let j=i;j<i+3;j++){a.set(p[f[j]],6*j);a.set(n,6*j+3)}
 }
 const buffer=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,buffer);gl.bufferData(gl.ARRAY_BUFFER,a,gl.STATIC_DRAW);
 return {size:f.length,color,buffer}
}
function render(){
 const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(2,window.devicePixelRatio||1);
 if(!gl||!program||!w||!h)return;
 canvas.width=w*d;canvas.height=h*d;gl.viewport(0,0,canvas.width,canvas.height);
 gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);if(!models.length)return;
 const r=[Math.cos(yaw),Math.sin(yaw),0],z=[Math.sin(yaw)*Math.cos(pitch),-Math.cos(yaw)*Math.cos(pitch),Math.sin(pitch)],u=cross(z,r),
 s=.46*Math.min(w,h)*zoom/extent,loc=k=>gl.getUniformLocation(program,k);
 gl.uniformMatrix3fv(loc('eye'),false,[0,1,2].flatMap(i=>[r[i],u[i],z[i]]));
 gl.uniform3fv(loc('offset'),center);gl.uniform3fv(loc('scale'),[2*s/w,2*s/h,-.98/extent]);gl.uniform1i(loc('cut'),cut?1:0);
 models.forEach(m=>{gl.uniform3fv(loc('color'),m.color);gl.bindBuffer(gl.ARRAY_BUFFER,m.buffer);
  ['pos','n'].forEach((k,i)=>{const t=gl.getAttribLocation(program,k);gl.enableVertexAttribArray(t);gl.vertexAttribPointer(t,3,gl.FLOAT,false,24,i*12)});
  gl.drawArrays(gl.TRIANGLES,0,m.size)
 });
 const line=$('points').querySelector('line');
 $('points').querySelectorAll('circle').forEach((c,i)=>{
   const p=sub(points[i],center),x=w/2+s*dot(r,p),y=h/2-s*dot(u,p);
   c.setAttribute('cx',x);c.setAttribute('cy',y);line.setAttribute('x'+(i+1),x);line.setAttribute('y'+(i+1),y)
 })
}
function reset(){yaw=.66;pitch=.42;zoom=1;cut=false;$('cut').setAttribute('aria-pressed','false');render()}
function choose(i){
 idx=(i+pairs.length)%pairs.length;list.selectedIndex=idx;
 const p=pairs[idx],q=p.witness;
 set('count',(idx+1)+' / '+pairs.length);set('first',p.parts[0]);set('second',p.parts[1]);set('kind',states[p.classification]||p.classification);
 set('action',p.action);set('fits',p.rule_id||p.matched_fit_ids.join(', ')||'未确认');
 set('q',Number(p.at_q.toFixed(5))+(p.unit==='deg'?'°':' mm'));set('margin',p.residual_mm.toFixed(4)+' mm');
 set('gap',q?q.gap_mm.toFixed(4)+' mm':'待核');
 set('coords',q?[q.a_mm,q.b_mm].map(v=>v.map(x=>x.toFixed(4)).join(', ')).join('\\n'):'无坐标');
 models.forEach(m=>gl.deleteBuffer(m.buffer));models=[];extent=.01;
 $('points').style.visibility='hidden';set('err','');
 if(!gl||!program||p.error||!q){render();set('err',p.error||'三维显示不可用，请检查 WebGL 与见证数据');return}
 points=[q.a_mm,q.b_mm];center=points[0].map((v,i)=>(v+points[1][i])/2);
 models=p.models.map((id,j)=>build(id,q.transforms[p.parts[j]],rgb[j]));
 $('points').style.visibility='visible';reset()
}
set('project',data.project+' · '+(data.revision||'数字预演'));
pairs.forEach((p,i)=>list.add(new Option((i+1)+'  '+p.parts.join(' / '),String(i))));
if(pairs.length){
 try{if(gl)gpu();choose(0)}catch(e){set('err',String(e))}
 list.onchange=()=>choose(list.selectedIndex);$('prev').onclick=()=>choose(idx-1);$('next').onclick=()=>choose(idx+1);
 $('cut').onclick=()=>{cut=!cut;$('cut').setAttribute('aria-pressed',String(cut));render()};
 $('reset').onclick=reset;$('closeup').onclick=()=>{zoom=Math.max(1,extent/4);render()};
 const change=f=>{zoom=Math.max(.3,Math.min(500,zoom*f));render()};
 $('plus').onclick=()=>change(1.4);$('minus').onclick=()=>change(1/1.4);
 let drag;
 canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]};
 canvas.onpointermove=e=>{if(!drag)return;yaw-=(e.clientX-drag[0])*.01;pitch=Math.max(-1.56,Math.min(1.56,pitch+(e.clientY-drag[1])*.01));drag=[e.clientX,e.clientY];render()};
 canvas.onlostpointercapture=()=>{drag=null};
 canvas.addEventListener('wheel',e=>{e.preventDefault();change(e.deltaY>0 ? .84 : 1/.84)},{passive:false});window.onresize=render;
 canvas.addEventListener('webglcontextlost',()=>set('err','三维上下文丢失，请重新载入页面。'));
}else{$('points').style.visibility='hidden';set('err','本次没有可展示的运动零件对。请查阅整机报告。');document.querySelectorAll('select,button').forEach(b=>b.disabled=true)}
</script></html>"""
