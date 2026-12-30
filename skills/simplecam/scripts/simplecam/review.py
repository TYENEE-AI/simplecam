from collections import Counter
from pathlib import Path
from . import __version__
from .common import QUESTIONS, STATES, digest, item, key_by_id, require, read, save, sha
from .capability import profile, constraints
from .manufacture import inspect
from . import fits, feedback, delivery


def evaluate(path,out,stage="check",rerun=(),previous=None,*,codesign=False):
    case=read(path)
    require(case["schema"]=="simplecam.case/1","case schema mismatch")
    return _evaluate(case, Path(path).resolve().parent, Path(out), stage, rerun, previous, codesign)


def _evaluate(case, root, out=None, stage="plan", rerun=(), previous=None, codesign=False):
    """One decision path. Without an output directory, return the CAD preflight in memory."""
    require(out is not None or stage=="plan","only planning can run without output")
    require(case.get("schema","simplecam.case/1")=="simplecam.case/1","case schema mismatch")
    require(case["project"] and case["revision"] and case["intent"],"missing project, revision or intent")
    cfg, findings=profile(case["machine"])
    parts=key_by_id(case["parts"])
    if stage=='plan':
        from .intent import checked,draft
        missing=[p['id'] for p in parts.values() if p['stock'] and not p.get('sha256')]
        if missing:
            findings.append(item('fit','@intent','unknown','intent.stock',
                '未绑定全部标准件，仅进行概念试算。','提交库存件来源后生成工单。',parts=missing))
        elif 'design' in case and out is not None:
            save(out/'design.intent.json',draft(case))
        refs=[(p['id'],p) for p in parts.values() if p['stock'] and p.get('file') and p.get('sha256')]
        refs.extend(('@intent',r) for r in case.get('design',{}).get('sources',[]))
        for target,ref in refs:
            try:checked(ref,root)
            except (KeyError,TypeError,OSError,ValueError) as e:
                findings.append(item('fit',target,'blocked','source.preflight',str(e)[:200],
                                     '重新绑定工单来源或锁定件。'))
    if stage=='check' and ('design' in case or 'dfam' in case) and 'intent' not in case.get('closure',{}):
        findings.append(item('fit','@intent','blocked','intent.missing','缺少 CAD 导出回执。','重新绑定设计意图。'))
    require(all(isinstance(p["stock"],bool) for p in parts.values()),"stock must be a boolean")
    require(set(rerun)<={i for i,p in parts.items() if not p["stock"]},"select custom parts by id")
    ctx={"root":Path(root).resolve(),"out":out,"profile":cfg,"parts":parts}
    from . import process_tests,rules
    process_tests.apply(case,ctx)
    from .metrology import attach
    attach(case,ctx,findings)
    if 'gauging'in ctx and out is not None:save(out/'applied-gauges.json',ctx['gauging'])
    ctx["strict_dfm"]="closure" in case
    snapshot={i:{k:v for k,v in p.items() if k not in ("dfm","file")} for i,p in parts.items()}
    require(stage in ("plan","check"),"unknown job")
    require(not rerun or (stage=="check" and cfg["process"]=="fdm"),"live DFM supports FDM checks only")
    design=dict(intent=case["intent"],process=cfg["process"],locked=[k for k,p in parts.items() if p["stock"]],
                mutable=[k for k,p in parts.items() if not p["stock"]],
                preserve=case.get("preserve",[]),concept=case.get("brief",{}))
    if cfg["process"]=="fdm":
        design.update(print_mm=cfg["usable_mm"],wall_screen_mm=cfg["wall_screen_mm"],
                      floor_screen_mm=cfg["floor_screen_mm"])
        if stage=="plan":
            for key,task in (("split","明确分件与接缝的固定方式。"),("pose","预选打印面和支撑拆除通道。"),
                             ("sequence","确认先后次序、工具通道和拆卸方向。"),("return_if","写明回到构型阶段的条件。")):
                if not design["concept"].get(key):
                    findings.append(item("make","@concept","unknown","design."+key,"构型方案待补充。",task))
    if not parts:
        findings.append(item("make","@design","unknown","design.split","尚未分件。","提出功能模块、拆分与接口。"))
    if 'dfam' in case:
        from .dfam import assess
        findings.extend(assess(case,dict(ctx,stage=stage)))
    if stage!="plan":
        for key,p in parts.items():
            rows,extra=inspect(p,ctx,key in rerun)
            findings.extend(rows)
            snapshot[key].update(extra)
    if cfg["process"]=="fdm":
        findings.extend(constraints({"parts":list(snapshot.values())},cfg))
    findings.extend(fits.check(case,ctx))
    if stage=='plan' and 'connections' in case.get('closure',{}):
        from .connections import analyze
        # Pre-CAD length and snap ranges must not depend on files that do not yet exist.
        planned=dict(ctx,parts={i:{k:v for k,v in p.items() if k!='file'} for i,p in parts.items()})
        result=analyze(case,planned)
        findings.extend(result['findings'])
        design['connections']=result['links']
    if stage=="check" and case.get("probe_fits"):
        from .sections import probe
        findings.extend(probe(case,ctx))
    fit_hashes={op["id"]:digest(op) for op in case.get("fits",[])}
    for k in sorted(set(case.get("required_fits",[]))-fit_hashes.keys()):
        findings.append(item("fit",k,"unknown","fit.missing","配合清单未覆盖此接口。","补充接口尺寸链。"))
    if stage=="plan" and any(not p["stock"] for p in parts.values()):
        findings.append(item("make","@geometry","unknown","design.pending","尚未核对实际定向几何。","完成 CAD 后逐件预检。"))
    extras=None
    candidate={}
    if stage=="check" and (codesign or "codesign" in case or "closure" in case or
                           (previous and read(previous).get("codesign"))):
        from .codesign import run
        extras,rows,candidate=run(case,ctx,previous,codesign)
        findings.extend(rows)
    inspected=case
    old=case.get("assembly",{})
    # Only fill missing instructions. A failed original is still audited even
    # when the planner can demonstrate a viable alternative.
    if (candidate.get("moves") and candidate.get("verified_geometry") and
            not old.get("evidence") and (not old.get("moves") or
            any("waypoints_mm" not in m for m in old["moves"]))):
        inspected=dict(case,assembly=dict(old,moves=candidate["moves"],precedes=candidate["precedes"]))
        findings.append(item("insert","@plan","warning","planner.proposal",
                         "装入步骤来自新候选。","核对夹持、工具及供货声明后再采用。"))
    if inspected.get("assembly"):
        from . import assembly
        if stage=="plan":
            ctx={**ctx,"parts":{k:{field:v for field,v in p.items() if field!="file"} for k,p in parts.items()}}
        for row in assembly.check(inspected,ctx):
            if (extras and row["code"]=="motion.coverage" and not old.get("motions")
                    and extras["travel"] and set(old.get("required_motions",[]))<=
                    {m["id"] for m in extras["travel"]}):
                continue
            findings.append(row)
    else:
        for q,code,action in (("insert","route","指定装入方向、次序和工具。"),("retain","links","标明止退、拆卸与保持要求。"),
                              ("operate","motion","指定行程、工作间隙及工况。")):
            findings.append(item(q,"@assembly","unknown","missing."+code,"未提供装配依据。",action))
    for q in case.get("issues",[]):
        require(q["question"] in QUESTIONS and q["status"] in ("blocked","unknown","warning"), "invalid external issue")
        findings.append(q)
    samples,scopes=delivery.measurements(case,ctx)
    findings.extend(samples)
    extras08=rules.addons(case,ctx,stage,findings)
    from .adapt import check as applied
    extensions=applied(case,dict(ctx,parts=parts,stage=stage))
    if 'dfma' in case or 'dfam' in case:
        from .obligations import assess
        from .coordination import graph
        bundle=assess(case,dict(ctx,stage=stage,extensions=extensions),findings)
        bundle['feature_graph']=graph(case)
        findings.extend(bundle['findings'])
        extras08['obligations']=bundle
    for bundle in extensions.values():findings.extend(bundle['findings'])
    extras08.update(extensions)
    book=extras08['rules']
    edits=feedback.propose(case,parts,findings)
    edits['manufacturing']=book['proposals']
    edits['rules_sha256']=book['active_sha256']
    if extensions:
        edits['updates']={k:v['proposals'] for k,v in extensions.items()if v.get('proposals')}
    changes=feedback.compare(previous,case,snapshot,cfg,findings,book,extras08) if previous else {}
    for link in case.get("artifacts",[]):
        src=ctx["root"]/link["file"]
        if not src.is_file() or sha(src)!=link["sha256"]:
            findings.append(item("make","@delivery","unknown","evidence.delivery","交付物缺失或已变化。","从当前版本重新生成交付物。"))
    rules.finalize(book,findings)
    if out is None:
        screen=dict(schema="simplecam.preflight/1",case_sha256=digest(case),profile_sha256=digest(cfg),
                    findings=findings,edits=edits,changes=changes,physical_release=False,**extras08)
        if "gauging" in ctx:
            screen.update(gauging=ctx["gauging"],metrology=case["metrology"])
        return screen
    refs={}
    for name,obj in extras08.items():
        dest=Path(out)/(name+'.json')
        save(dest,obj)
        refs[name]=dict(file=dest.name,sha256=sha(dest))
    design['manufacturing']={'rules_sha256':book['active_sha256'],'reports':refs}
    questions={}
    for k,label in QUESTIONS.items():
        rows=[r for r in findings if r["question"]==k]
        counts=Counter(r["status"] for r in rows)
        questions[k]=dict(label=label,counts=dict(counts),status=max(counts,key=STATES.index,default="unknown"))
    tasks=feedback.feedback(case,parts,findings)
    result=dict(schema="simplecam.report/1",version=__version__,project=case["project"],revision=case["revision"],
                intent=case["intent"],motion_hash=case.get("motion_hash"),changes=changes,feedback=tasks,edits=edits,
                stage=stage,case_sha256=digest(case),profile=cfg,profile_sha256=digest(cfg),fit_hashes=fit_hashes,
                questions=questions,parts=snapshot,findings=findings,physical_release=False)
    design["budgets_mm"]={f["target"]:f["budget_mm"] for f in findings if "budget_mm" in f}
    result["design"]=design
    result['rules']=book
    result['manufacturing']=refs
    result.update(extensions)
    if 'obligations' in extras08:result['obligations']=extras08['obligations']
    if 'gauging'in ctx:result['gauging']=ctx['gauging']
    result["sample_scopes"]=scopes
    if extras:result["codesign"]=extras
    if stage=="check" and "closure" in case:
        from .closure import finish
        result['closure']=finish(case,ctx,result,previous)
    result["handoff"]=delivery.prepare(inspected,result,ctx["root"])
    if extras:
        result["handoff"]["codesign"]=extras["artifacts"]
        result["handoff"]["recipe_source"]="proposal" if inspected is not case else "input"
    result["report_sha256"]=digest(result)
    if stage=="check":
        delivery.write(out,result)
    save(Path(out)/"design.json",design)
    save(Path(out)/"edits.json",edits)
    save(Path(out)/"report.json",result)
    return result
