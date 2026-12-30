"""Trial handoff and condition-specific observations, never machine commands."""
import csv
import io
from pathlib import Path

from .common import digest, number, item, require, save


def measurements(case, ctx):
    """Compare first articles to explicit acceptance limits without fitting a global compensation."""
    cfg,parts=ctx["profile"],ctx["parts"]
    scopes={i:digest([cfg,p.get("sha256"),p.get("material"),p.get("rotation"),p.get("lot")])
            for i,p in parts.items() if not p["stock"]}
    records=[]
    seen=set()
    for x in case.get("samples",[]):
        key=x["part"]
        require(key in scopes and x["id"] not in seen and x["id"] and x["feature"],"invalid measurement identity")
        seen.add(x["id"])
        v=x["measured_mm"]
        lo,hi=x["accepted_mm"]
        require(all(number(y) for y in (v,lo,hi,x["nominal_mm"])) and lo<=hi,"invalid first article limits")
        match=x["scope"]==scopes[key] and parts[key].get("sha256") and parts[key].get("rotation")
        ok=lo<=v<=hi
        records.append(item("fit",key,"unknown" if not match else "pass" if ok else "blocked",
                            "sample.obsolete" if not match else "sample.dimension",
                            f"{x['feature']} 量测 {v} mm，验收 [{lo}, {hi}] mm。",
                            "当前条件与试片不符，请重测。" if not match else
                            "仅保留该特征的观测。" if ok else "隔离该首件并复核局部补偿、配对件和工艺。",
                            parts=[key],sample=x,delta_mm=round(v-x["nominal_mm"],6)))
    return records,scopes


def table(path,header,rows):
    def safe(s):
        if isinstance(s,str) and s.lstrip().startswith(("=","+","-","@")):
            return "'"+s
        return s
    buf=io.StringIO(newline="")
    w=csv.writer(buf)
    w.writerow(header)
    for row in rows:
        w.writerow([safe(x) for x in row])
    path.write_text(buf.getvalue(),encoding="utf-8-sig")


def prepare(case,report,root):
    parts=report["parts"]
    statuses=report["questions"]
    candidates,stock,holds,display={},{},[],[]
    for key,p in parts.items():
        if p["stock"]:
            stock.setdefault(p.get("sku") or key,[]).append(key)
            continue
        if p.get("display_only"):
            display.append(key)
            continue
        if not p.get("dfm") or any((t["status"]=="blocked" or (t["status"]=="unknown" and t["code"]=="fit.section"))
                                   and (key in t["parts"] or t["target"]=="@machine")
                                   for t in report["feedback"]):
            holds.append(key)
            continue
        candidates.setdefault(p.get("material") or "?",[]).append(key)
    steps=[]
    stopped=False
    for n,m in enumerate(case.get("assembly",{}).get("moves",[]),1):
        for j,op in enumerate([*m.get("prep",[]),m],1):
            target="@step."+str(n)+("."+str(j) if op is not m else "")
            issues=[r["code"] for r in report["findings"] if r["status"] in ("blocked","unknown")
                    and (r["target"]==target or (r["question"] in ("make","fit","retain")
                         and set(op["ids"]).intersection(r.get("parts",[]))))]
            stopped=stopped or bool(issues) or bool(set(op["ids"]).intersection(holds))
            steps.append(dict(step=n,bench_step=j if op is not m else None,parts=op["ids"],
                              method=op["method"],waypoints_mm=op.get("waypoints_mm",{}),
                              preview_only=stopped,reasons=issues))
    artifacts=[]
    for ref in case.get("artifacts",[]):
        artifacts.append({**ref,"file":str((root/ref["file"]).resolve())})
    blocked=any(v["status"]=="blocked" for v in statuses.values())
    coverage=(any(v["status"]=="unknown" for v in statuses.values()) or
              any(x["disposition"]=="review" for x in report["changes"].get("history",[])))
    return dict(schema="simplecam.trial/1",stage="redesign" if blocked else "needs_evidence" if coverage else "trial_review",
                physical_release=False,print_authorized=False,inventory=stock,dfm_candidates=candidates,
                assembly_preview_only=bool(blocked or coverage or stopped),
                system_blockers=[dict(target=r["target"],code=r["code"]) for r in report["findings"]
                                 if r["status"]=="blocked"],
                hold=holds,display_only=display,steps=steps,source_artifacts=artifacts,
                next=["按同材同向验证局部试片","复核实际预设、切片、支撑和首层","测量首件","按动作试装、止退与带载复核"])


def write(out,report):
    out=Path(out)
    bundle=report["handoff"]
    save(out/"trial.json",dict(bundle,report_sha256=report["report_sha256"]))
    rows=[]
    for i,p in report["parts"].items():
        status=("stock" if p["stock"] else "display" if i in bundle["display_only"] else
                "hold" if i in bundle["hold"] else "dfm_candidate")
        rows.append([i,status,p.get("sku"),p.get("material"),p.get("plate"),p.get("step"),p.get("sha256")])
    table(out/"bom.csv",["实例","分类","型号","材料","来源盘","来源步骤","模型摘要"],rows)
    table(out/"actions.csv",["主步骤","预装","方法","成员","装入路点 mm"],
          [[s["step"],s["bench_step"],s["method"]," / ".join(s["parts"]),str(s["waypoints_mm"])] for s in bundle["steps"]])
    table(out/"samples.csv",["part","scope","id","feature","nominal_mm","measured_mm","min_mm","max_mm"],
          [[k,scope] for k,scope in report["sample_scopes"].items()])
