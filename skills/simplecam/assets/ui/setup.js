const {catalog, config, factors} = data;
const initial = config.machine;
const customMode = "";
const has = name => Object.prototype.hasOwnProperty.call(catalog, name);
const fields = ["length", "width", "height"];
const tolerances = {printed:"打印件尺寸", stock:"标准件尺寸", offset:"中心偏移", face:"端面偏差"};
const spec = () => has($("model").value) ? catalog[$("model").value] : null;
const value = k => $(k).valueAsNumber;

function addMeasure(group, name, title, amount) {
  const label = document.createElement("label");
  const el = document.createElement("input");
  el.id = name; el.type = "number"; el.min = 0; el.step = "any";
  el.value = amount; el.required = true;
  label.append(title, el); $(group).append(label);
}
function setSize() {
  const size = spec()?.build_modes_mm[$("mode").value];
  fields.forEach((k,i) => {
    $(k).value = size ? size[i] : "";
    $(k).placeholder = "mm";
  });
}
function hardware() {
  const s = spec();
  $("modeField").hidden = !s;
  $("customField").hidden = !!s;
  $("bounds").hidden = !!s;
  $("mode").replaceChildren();
  if (s) {
    const keys = Object.keys(s.build_modes_mm);
    for (const k of keys) $("mode").add(new Option(modes.get(k) || k,k));
    $("mode").disabled = keys.length === 1;
    $("mode").value = s.default_mode;
    $("nozzle_mm").value = s.nozzle_mm;
  }
  $("materials").replaceChildren(...(s?.materials || []).map(m => new Option(m)));
  $("nozzles").replaceChildren(...(s?.supported_nozzles_mm || []).map(n => new Option(n)));
  setSize();
}

function buildVolume([X,Y,Z], inset) {
  const svg = $("printer");
  svg.replaceChildren();
  const scale = Math.min(392/(X+Y), 327/(Z+.39*(X+Y)));
  const px = ([x,y,z]) => [260+scale*(x-X/2-y+Y/2),214+scale*((x-X/2+y-Y/2)*.39-z+Z/2)];
  const draw = (name, props) => {
    const el = document.createElementNS(svg.namespaceURI, name);
    for (const [k,v] of Object.entries(props)) el.setAttribute(k, v);
    svg.append(el); return el;
  };
  const shape = (pts, fill, stroke, extras={}) => draw("polygon",
    {points:pts.map(p=>px(p).join(",")).join(" "),fill,stroke,...extras});
  const line = (a,b,color="#5c82bb",dash="") => {
    const [x1,y1] = px(a),[x2,y2] = px(b);
    draw("line",{x1,y1,x2,y2,stroke:color,"stroke-dasharray":dash});
  };
  const plane = (z,d=0) => [[d,d,z],[X-d,d,z],[X-d,Y-d,z],[d,Y-d,z]];
  const raised = Z*.028;
  const bed = plane(0), roof = plane(Z), lower = plane(-raised);
  for (let i=1; i<=2; i++) shape([bed[i],bed[i+1],lower[i+1],lower[i]],i===1?"#11366f":"#315a9f","#143a70");
  shape(bed,"#789bca","#143a70");
  shape(plane(0,inset),"#2053ad","#fff");
  const n = Math.min(32,Math.max(8,Math.round(Math.max(X,Y)/14)));
  for (let i=1;i<n;i++) {
    line([X*i/n,0,0],[X*i/n,Y,0],"#ffffff33");
    line([0,Y*i/n,0],[X,Y*i/n,0],"#ffffff33");
  }
  for(let i of [0,3]) {
    const j = (i+1)%4;
    shape([bed[i],bed[j],roof[j],roof[i]],i?"#729edf20":"#719ded13","#789cd1");
  }
  for(let i=1;i<=4;i++) {
    const u = Z*i/5;
    line([0,0,u],[X,0,u],"#88a7cf66");
    line([0,0,u],[0,Y,u],"#88a7cf66");
  }
  // An illustrative extrusion path. It is never exported as a machine instruction.
  const size = Math.min(X,Y,Z)*.5;
  const path = (u,v,w) => [X*.5+u*size,Y*.5+v*size,w*size];
  for(let i=0;i<6;i++) {
    const a = .4-i*.044, b = .32-i*.044;
    shape([path(-a,-b,0),path(a,-b,0),path(a,b,0),path(-a,b,0)],"none","#ffbd78",{"stroke-width":1.5});
  }
  const [x,y] = px(path(.4,.32,0)), t = size*scale/95;
  const trace = (d, fill, stroke="#133565") => draw("path",{d,fill,stroke,transform:"translate("+x+" "+y+") scale("+t+")","stroke-linejoin":"round"});
  trace("M-16 -43h32v22L6 -7H3V0h-6v-7h-3l-10-14Z","#ffa849");
  trace("M-16 -23 0 -17 16 -23 M0 -17V-7","none");
  trace("M-31 -93 0 -105 31 -93V-44L0 -32 -31 -44Z","#fbfdff");
  trace("M0 -81 31 -93V-44L0 -32Z","#a9c6ec");
  trace("M-31 -93 0 -81 31 -93","none");
  for(let i=0;i<4;i++) trace("M-24 "+(-79+i*7)+" l18 7","none");
  shape(roof,"#ffffff33","#628abe",{"stroke-width":1.3});
  for(let i=1;i<4;i++) line(bed[i],roof[i],"#4c72a6",i===2?"4 4":"");
  const dim = (a,b,offset,angle,label) => {
    const [x1,y1] = px(a),[x2,y2] = px(b);
    const x = (x1+x2)/2+offset[0], y = (y1+y2)/2+offset[1];
    const el = draw("text",{x,y,fill:"#2a507c","text-anchor":"middle",transform:"rotate("+angle+" "+x+" "+y+")","font-size":"15","font-family":"Consolas,monospace"});
    el.textContent = label;
  };
  dim(bed[1],bed[2],[11,26],-21,"Y "+mm(Y));
  dim(bed[2],bed[3],[-11,26],21,"X "+mm(X));
  dim(bed[1],roof[1],[26,0],-90,"Z "+mm(Z));
}
function refresh(submit=false) {
  const s = spec();
  const model = s ? $("model").value : $("custom").value.trim();
  const material = $("material").value.trim(), plate = $("plate").value.trim();
  const build = fields.map(value), edge = value("inset_mm");
  const n = value("nozzle_mm"), h = value("layer_mm");
  const dev = Object.fromEntries(Object.keys(tolerances).map(k => [k,value(k)]));
  const errors = [], notices = [];
  function check(id, valid, msg) {
    if (!valid) errors.push([id,msg]);
    $(id).setAttribute("aria-invalid",String(!valid));
  }
  const textOK = text => text && !/[\x00-\x1f\x7f]/.test(text);
  if (!s) check("custom",textOK(model)&&!has(model),"请填写自定义设备名，已收录机型请从列表选择。");
  fields.forEach((f,i)=>check(f,build[i]>0,"请填写正数成型尺寸。"));
  check("material",textOK(material),"请填写实际耗材名。");
  check("plate",textOK(plate),"请填写实际打印板。");
  check("nozzle_mm",n>0,"喷嘴直径必须大于零。");
  check("layer_mm",h>0 && h<n,"层高应大于零且小于喷嘴直径。");
  check("inset_mm",edge>=0 && edge*2<Math.min(build[0],build[1]),"留边过大或缺失，请核对剩余空间。");
  for(const [k,v] of Object.entries(dev)) check(k,v>0,tolerances[k]+"需填写正数试算值。");
  if(!s) notices.push("自定义机型需自行核对成型范围、喷嘴及材料适配。");
  if(s?.supported_nozzles_mm && !s.supported_nozzles_mm.includes(n)) notices.push("目录未确认该喷嘴。");
  if(s?.materials && !s.materials.some(m=>m.toLowerCase()===material.toLowerCase())) notices.push("目录未确认该材料。");
  const ratio = s?.recommended_layer_nozzle_ratio;
  if(ratio && (h<n*ratio[0]-1e-8 || h>n*ratio[1]+1e-8)) notices.push("层高超出目录建议范围。");
  $("space").textContent = model || "自定义 FDM";
  $("volume").textContent = dimensions(build)+" mm";
  const valid = build.every(a=>a>0) && edge>=0 && edge*2<Math.min(...build.slice(0,2));
  if(valid) buildVolume(build,edge); else $("printer").replaceChildren();
  $("area").textContent = valid ? dimensions([build[0]-2*edge,build[1]-2*edge,build[2]])+" mm" : "—";
  $("wall").textContent = n>0 ? mm(factors.wall_mm*n)+" mm" : "—";
  $("floor").textContent = h>0 ? mm(factors.floor_mm*h)+" mm" : "—";
  $("notes").textContent = errors.length ? errors[0][1] : notices.join(" ");
  $("handoff").textContent = "将配置交给 Agent 做设计预检。切片、首件与实装仍需验证。";
  if (!submit) return;
  if (errors.length) {
    const field = $(errors[0][0]);
    if ($("allowances").contains(field)) $("allowances").open = true;
    field.focus(); return;
  }
  const machine = {model, process:"fdm", build_mm:build, nozzle_mm:n, layer_mm:h, inset_mm:edge, plate, tolerances:dev};
  if(s) machine.mode = $("mode").value;
  const file = JSON.stringify({schema:config.schema,machine,material,calibrated:false},null,2);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([file],{type:"application/json"}));
  a.download = "simplecam-profile.json";
  document.body.append(a); a.click(); a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),60000);
  $("handoff").textContent = "请将下载的 simplecam-profile.json 和设计需求一起交给 Agent，说明哪些尺寸不能改。";
}

for(const name of Object.keys(catalog).sort()) $("model").add(new Option(name,name));
$("model").add(new Option("自定义 FDM",customMode));
$("model").value = has(initial.model) ? initial.model : customMode;
fields.forEach((f,i)=>addMeasure("bounds",f,["X","Y","Z"][i]+" · mm",initial.build_mm[i]));
addMeasure("tolerances","inset_mm","打印板每侧留边",initial.inset_mm);
for (const [k,name] of Object.entries(tolerances)) addMeasure("tolerances",k,name,initial.tolerances[k]);
hardware();
if(spec()) $("mode").value = initial.mode;
else $("custom").value = initial.model;
for (const k of ["plate","nozzle_mm","layer_mm"]) $(k).value = initial[k];
$("material").value = config.material;
fields.forEach((f,i)=>$(f).value = initial.build_mm[i]);
if(spec() && initial.build_mm.some((n,i)=>n!==spec().build_modes_mm[initial.mode][i])) {
  $("bounds").hidden = false;
  fields.forEach(k=>$(k).readOnly=true);
}
$("setup").addEventListener("input", e => {
  if(e.target === $("model") || e.target === $("mode")) {
    fields.forEach(k=>$(k).readOnly=false);
    if(e.target === $("model")) hardware();
    else { $("bounds").hidden=true; setSize(); }
  }
  refresh();
});
$("setup").addEventListener("submit",e=>{e.preventDefault();refresh(true)});
refresh();
