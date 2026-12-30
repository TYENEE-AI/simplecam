const {project,stage,revision,findings,questions,comparison,handoff,parts,process:settings} = data;
const entries = Object.entries, keys = Object.keys;
const known = (obj,k) => Object.prototype.hasOwnProperty.call(obj,k);
const states = {blocked:"阻断",unknown:"待核",warning:"提醒",pass:"通过"};
const targetNames = new Map(entries({"@intent":"设计输入","@concept":"构型方案","@machine":"打印条件","@assembly":"装配方案","@motion":"运动范围",
  "@checks":"受力与变形","@travel":"运动行程","@joints":"运动关系","@links":"连接与止退","@drives":"驱动条件"}));
const place = v => targetNames.get(v) || v;
const stageName = s => s==="plan" ? "设计预检" : "模型复核";
const statusOf = s => known(states,s) ? states[s] : s;
const totals = keys(states).map(s=>findings.filter(f=>f.status===s).length);
let state = keys(states).find((_,i)=>totals[i]) || "unknown", chosen, move=0;
const viewer = modelViewer(parts);
const steps = handoff.steps || [];
const meshes = keys(parts).filter(k=>parts[k].mesh||parts[k].box);
const sourceType = meshes.some(k=>parts[k].mesh) ? (meshes.some(k=>parts[k].box)?"STEP 与方体":"STEP 预览") : "声明方体";
const source = meshes.length ? sourceType+" · "+meshes.length+" / "+keys(parts).length+" 件" : "未嵌入几何";
const actionNames = new Map(entries({base:"基准件",rigid:"刚性移入",thread:"螺纹连接",snap:"卡接",press:"压入",flex:"弹性装配",rotate:"旋转"}));
function el(tag,text,cls) {
  const e = document.createElement(tag);
  if(text!=null)e.textContent=text;
  if(cls)e.className=cls;
  return e;
}
function partKeys(f) {
  return [...new Set([...(f.parts||[]),...(f.pair||[]),f.target]
    .map(id=>known(parts,id)?id:String(id).split("::")[0]).filter(id=>known(parts,id)))];
}
// Order only within each status. Preserve the complete set and the engine's verdicts.
function priority(f) {
  if(f.budget_mm)return 0;
  if(!partKeys(f).length)return 8;
  return 1+["fit","insert","retain","make","operate"].indexOf(f.question);
}
findings.sort((a,b)=>priority(a)-priority(b));
function see(title, active=[], extra={}) {
  $("where").textContent=title || "全组";
  const shown = active.filter(k=>meshes.includes(k)).length;
  $("source").textContent=source;
  const legend = [];
  if(meshes.length) {
    if(shown) legend.push("蓝色为选中件");
    if(active.length>shown)legend.push("缺 "+(active.length-shown)+" 件几何");
    if(extra.points?.some(f=>meshes.includes(f.part))) legend.push("橙圈为声明中心");
    legend.push("拖动旋转");
  }
  $("legend").textContent=legend.join("  ·  ");
  $("readout").replaceChildren();
  for(const k of active){
    const p=parts[k], line=el("div",null,"dimensions");
    line.append(el("strong",k),el("span",p.stock?"标准件":"定制件"+(p.material?" · "+p.material:"")));
    if(p.bounds_mm)line.append(el("span","打印包络 "+dimensions(p.bounds_mm)+" mm"));
    $("readout").append(line);
  }
  viewer({active,...extra});
}
$("project").textContent=project;
$("run").textContent=stageName(stage)+"  /  "+[settings.model,settings.nozzle_mm?mm(settings.nozzle_mm)+" mm 喷嘴":null].filter(Boolean).join(" · ");
const hasUnknown = handoff.stage==="needs_evidence" || Object.values(questions).some(q=>q.status==="unknown");
$("decision").textContent=totals[0]?totals[0]+" 项阻断，先回改设计":hasUnknown?"需要补充证据":totals[2]?"复核提醒项":"已检项未见阻断";
$("decision").className=totals[0]?"blocked":hasUnknown?"unknown":"";
for(const [k,v] of entries(questions)) {
  $("category").add(new Option(v.label,k));
}
for(const [i,s] of keys(states).entries()) {
  const b=el("button",null,s);
  b.append(el("span",states[s]),el("strong",totals[i]));
  b.disabled=!totals[i]; b.dataset.state=s;
  b.onclick=()=>{state=s;$("category").value="";$("search").value="";review()};
  $("filters").append(b);
}
function rangeText(b) {
  return mm(b.low)+" 至 "+mm(b.high)+" mm";
}
function ranges(f) {
  const b=f.budget_mm;
  if(!b || ![b.low,b.high,b.min_allowed_mm,b.max_allowed_mm].every(Number.isFinite))return null;
  const from=Math.min(b.low,b.min_allowed_mm), to=Math.max(b.high,b.max_allowed_mm);
  if(!(to>from) || b.max_allowed_mm<b.min_allowed_mm)return null;
  const box=el("div",null,"range");
  function bar(label,lo,hi,cls) {
    const row=el("div",null,"split"),track=el("div",null,"track"),line=el("i",null,cls);
    row.append(el("b",label),el("span",rangeText({low:lo,high:hi})));
    line.style.left=100*(lo-from)/(to-from)+"%";line.style.width=100*(hi-lo)/(to-from)+"%";
    track.append(line);box.append(row,track);
  }
  bar("允许范围",b.min_allowed_mm,b.max_allowed_mm,"allowed");
  bar("预计间隙",b.low,b.high,f.status);
  return box;
}
function detail(f){
  chosen=f;
  const a=$("issue"), active=partKeys(f);
  const fitID=f.code==="dfm.local.region"?f.issue_id:f.code==="dfma.calibration"?
    keys(data.centers).find(k=>active.some(id=>f.target===k+"/"+id)):f.question==="fit"?f.target:null;
  const points = fitID && known(data.centers,fitID) ? data.centers[fitID].filter(p=>active.includes(p.part)) : [];
  const range=ranges(f);
  see(active.join("  +  ") || place(f.target),active,{points,range});
  a.replaceChildren(el("div",statusOf(f.status)+"  /  "+questions[f.question].label,"caption "+f.status),
    el("h2",[place(f.target),f.issue_id].filter(Boolean).join(" · ")),el("p",f.detail));
  if(f.code==="dfma.calibration") {
    a.querySelector("h2").textContent="核对首件尺寸";
    const budget=findings.find(i=>i.target===fitID&&i.budget_mm);
    if(budget) a.append(el("p",fitID+" · 预计间隙 "+rangeText(budget.budget_mm)+"，请按实际打印方向试配。"));
  }
  const budget=f.budget_mm;
  if(range && meshes.length) a.append(range);
  else if(!range && budget && [budget.low,budget.high].every(Number.isFinite)) {
    const table=el("dl",null,"budget");
    table.append(el("dt","预计间隙"),el("dd",mm(budget.low)+" 至 "+mm(budget.high)+" mm"));
    if([budget.min_allowed_mm,budget.max_allowed_mm].every(Number.isFinite))
      table.append(el("dt","允许间隙"),el("dd",mm(budget.min_allowed_mm)+" 至 "+mm(budget.max_allowed_mm)+" mm"));
    a.append(table);
  }
  if(Array.isArray(f.interval))a.append(el("p","核查区间  "+f.interval.map(mm).join(" – "),"mono"));
  const coords=[...new Set(points.map(pt=>pt.center.map(mm).join(", ")))];
  for(const xyz of coords)a.append(el("p","声明中心 XYZ  "+xyz+" mm","mono"));
  for(const edit of data.edits.filter(e=>e.interfaces?.includes(f.target))) {
    a.append(el("p","建议交给 CAD 修改  ·  "+edit.part+" / "+edit.name+"  "+mm(edit.old_mm)+" → "+mm(edit.new_mm)+" mm"));
  }
  if(f.action) {
    const next=el("div",null,"action");next.append(el("b","下一步"),el("span",f.action));a.append(next);
  }
  a.append(el("code",[f.code,f.issue_id].filter(Boolean).join(" / ")));
}
function review() {
  const q=$("category").value, term=$("search").value.trim().toLowerCase();
  for(const b of $("filters").children) b.setAttribute("aria-pressed",String(b.dataset.state===state));
  const rows=findings.filter(f=>f.status===state && (!q||f.question===q) &&
    [f.target,f.issue_id,f.detail,f.action,f.code,...partKeys(f)].join(" ").toLowerCase().includes(term));
  const queue=$("queue");
  queue.replaceChildren();
  if(!rows.length) {
    $("issue").replaceChildren(el("p","没有匹配的"+states[state]+"项。请切换状态或清除筛选。"));
    see("全组");return;
  }
  detail(rows.includes(chosen)?chosen:rows[0]);
  if(rows.length===1)return;
  queue.append(el("div",rows.length+" 项"+states[state],"caption"));
  const list=el("div",null,"scroll");
  let previous;
  for(const f of rows) {
    const b=el("button");
    b.append(el("span",place(f.target)),el("em",f.detail));
    b.setAttribute("aria-pressed",String(chosen===f));
    if(chosen===f)previous=b;
    b.onclick=()=>{
      previous.setAttribute("aria-pressed","false"); b.setAttribute("aria-pressed","true");
      previous=b; detail(f);
      if(innerWidth<800)$("issue").scrollIntoView({block:"nearest"});
    };
    list.append(b);
  }
  queue.append(list);
}
$("category").onchange=review; $("search").oninput=review;

function compare() {
  see("当前版");
  const box=$("history");
  box.replaceChildren(el("div","版本对照","caption"));
  if(!comparison) {
    box.append(el("h2","需要同一项目的上一版报告"),el("p","重新生成本页时加上 --previous 和上一版 report.json 的路径。"));
    return;
  }
  const prev=comparison.before;
  if(prev) {
    const table=el("table");
    const row=(...vals)=>{
      const tr=el("tr");
      vals.forEach(v=>tr.append(el("td",v))); table.append(tr);
    };
    row("检查","上版 · "+stageName(prev.stage),"当前 · "+stageName(stage));
    for(const [key,q] of entries(questions))row(q.label,prev.questions[key]?statusOf(prev.questions[key].status):"—",statusOf(q.status));
    box.append(el("h2",prev.revision+" → "+revision));
    for (const e of comparison.edits) {
      box.append(el("p","输入尺寸  ·  "+e.part+" / "+e.name+"  "+mm(e.old_mm)+" → "+mm(e.mm)+" mm","edit"));
    }
    for(const f of comparison.budgets) {
      const block=el("button",null,"pair");
      block.append(el("strong",f.target+"  ·  预计间隙"),el("span",
        statusOf(f.before.status)+"  "+rangeText(f.before.budget_mm)+"  →  "+
        statusOf(f.after.status)+"  "+rangeText(f.after.budget_mm)));
      block.onclick=()=>see(f.target,f.parts.filter(k=>known(parts,k)),{range:ranges(f.after)});
      box.append(block);
    }
    box.append(table);
  }
  box.append(el("p","下方按检查项编号对应。编号变化或证据缺失时，不能仅凭旧项消失判定修复。"));
  if(comparison.missing.length || comparison.missingTravel)box.append(el("p","缺少对应证据  "+[...comparison.missing,comparison.missingTravel?"travel":""].join(" "),"blocked"));
  const names={worse:"风险增加",margin_loss:"余量减少",lost_evidence:"未见同项证据",changed_basis:"依据变化",improved:"状态改善",margin_gain:"余量增加",new_coverage:"新增检查"};
  const val=s=>s==null?"—":s==="retested"?"已复验":typeof s==="number"?mm(s):statusOf(s);
  $("changes").replaceChildren();
  if(!comparison.changes.length)$("changes").append(el("p","未记录检查状态或可比数值的变化。"));
  for(const [name,title] of entries(names)) {
    const rows=comparison.changes.filter(r=>r.change===name);
    if(!rows.length)continue;
    const group=el("details"),list=el("div",null,"scroll");
    group.open=!$("changes").children.length;
    group.append(el("summary",title+" · "+rows.length));
    for(const row of rows) {
      const [code,target,issue,ids]=row.key;
      const active=[...new Set([target,issue,...(Array.isArray(ids)?ids:[ids])].filter(k=>known(parts,k)))];
      const b=el("button");
      const title=[target,issue,...(Array.isArray(ids)?ids:[ids])].filter(Boolean).join(" · ");
      b.append(el("span",title+"  /  "+code),el("em",val(row.before)+" → "+val(row.after)));
      b.onclick=()=>see(active.join(" + ")||place(target),active);
      list.append(b);
    }
    group.append(list);$("changes").append(group);
  }
}

function pathPreview() {
  const s=steps[move],visible=new Set(steps.slice(0,move+1).flatMap(row=>row.parts));
  const offset=new Map(),limits=new Map();
  for(const [id,path] of entries(s.waypoints_mm||{})) {
    if(!s.parts.includes(id) || !Array.isArray(path) || path.length<2 ||
       !path.every(p=>Array.isArray(p)&&p.length===3&&p.every(Number.isFinite)) ||
       !path.some(p=>p.some(Boolean)))continue;
    const t=$("path").valueAsNumber*(path.length-1)/100, i=Math.min(Math.floor(t),path.length-2);
    offset.set(id,path[i].map((a,j)=>a+(path[i+1][j]-a)*(t-i)));
    limits.set(id,path);
  }
  $("travel").hidden=!limits.size || !s.parts.some(k=>meshes.includes(k));
  see(s.parts.join(" + "),s.parts,{visible,offset,limits});
}
function assembly(){
  const a=$("moves");
  $("prev").disabled=move===0;
  $("next").disabled=move>=steps.length-1;
  if(!steps.length) {
    a.replaceChildren(el("h2","还没有装配路径"),el("p","请让设计端补充装配顺序与每步路径，再重新检查。"));
    see("全组");return;
  }
  const s=steps[move];
  const jump=el("select");
  jump.setAttribute("aria-label","跳到装配步骤");
  steps.forEach((row,i)=>jump.add(new Option((i+1)+" / "+steps.length+"  ·  "+row.parts.join(" + "),i)));
  jump.selectedIndex=move; jump.onchange=()=>{move=jump.selectedIndex; assembly()};
  a.replaceChildren(jump,el("h2",actionNames.get(s.method)||s.method),el("p",s.preview_only?"本步尚未放行。请先核对关联问题与之前的步骤。":"确认实际配合、固定方式和工具空间。","advice"));
  const reasons=[...new Set(s.reasons||[])];
  if(reasons.length) {
    const issues=findings.filter(f=>reasons.includes(f.code)&&f.status!=="pass"&&partKeys(f).some(k=>s.parts.includes(k)));
    const list=el("details");
    list.append(el("summary","关联问题 · "+reasons.length));
    for(const code of reasons)list.append(el("p",issues.find(f=>f.code===code)?.action||code));
    a.append(list);
  }
  $("stepnote").textContent="只预演报告中声明的顺序和位置。不能据此确认全路径无碰撞或连接可靠。";
  $("path").value=100; $("reset").click(); pathPreview();
}
$("prev").onclick=()=>{move--;assembly()};$("next").onclick=()=>{move++;assembly()};
$("path").oninput=pathPreview;
for(const b of document.querySelectorAll("[data-pane]")) {
  b.onclick=()=>{
    for(const other of document.querySelectorAll("[data-pane]")) {
      other.setAttribute("aria-pressed",String(b===other));
      $(other.dataset.pane).hidden=b!==other;
    }
    ({review,compare,assembly})[b.dataset.pane]();
  };
}
for(const [k,v] of [["当前版",revision],["设备",settings.model],["模式",modes.get(settings.mode)||settings.mode],
    ["可用范围",settings.usable_mm?dimensions(settings.usable_mm)+" mm":null],["打印板",settings.plate],
    ["层高",settings.layer_mm?mm(settings.layer_mm)+" mm":null],["SimpleCAM",data.version],
    ["报告 SHA-256",data.report_sha256],["上版 SHA-256",comparison?.before?.report_sha256]]) {
  if(v)$("record").append(el("dt",k),el("dd",v));
}
review();
