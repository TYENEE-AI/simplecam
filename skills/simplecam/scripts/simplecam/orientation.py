"""Choose among verified FDM rotations. Screen scores never confer clearance."""
from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
import subprocess
import numpy as np

from . import manufacture
from .common import STATES, digest, item, number, read, require, save, sha

CURRENT = "current_plus_z"
SCHEMA = "simplecam.orientation-evidence/1"


def _binding(part, ctx):
    """DFM evidence belongs to one specific source, instance, print frame and process."""
    cfg = ctx["profile"]
    require(cfg["process"] == "fdm" and not part["stock"] and not part.get("display_only"),
            "physical custom FDM parts only")
    src = (Path(ctx["root"]) / part["file"]).resolve()
    require(src.suffix.lower() in (".step", ".stp") and sha(src) == part["sha256"].lower(),
            "changed or missing STEP")
    require(manufacture.rotation(part["rotation"]), "invalid print rotation")
    require(part.get("material") and cfg.get("usable_mm") and cfg.get("layer_mm")
            and cfg.get("nozzle_mm"), "incomplete process")
    spec = dict(id=part["id"], source_sha256=sha(src), material=part["material"],
                rotation=part["rotation"], lot=part.get("lot"),
                **{k:cfg.get(k) for k in ("model","mode","nozzle_mm","layer_mm","build_mm",
                                           "usable_mm","plate","preset_sha256")})
    return src, spec


def _poses(ranking, spec):
    """Transform text-to-cad relative orientations to absolute print rotations."""
    m = ranking["measurements"]
    require(ranking["status"] == "ok" and ranking["ok"] is True and ranking["path"] == spec["id"]
            and not m["partial"] and m["process"] == "printing" and m["technology"] == "fdm",
            "candidate search incomplete")
    poses = {}
    for row in sorted(m["orientations"]["candidates"], key=lambda x: x["rank"]):
        name = row["orientation"]
        require(name not in poses and isinstance(name,str) and name, "invalid candidate ID")
        rel = row["rotation"]
        require(manufacture.rotation(rel), "invalid candidate rotation")
        if name == CURRENT:
            require(np.allclose(rel,np.eye(3),rtol=0,atol=1e-7), "invalid baseline rotation")
            rot = spec["rotation"]
        else:
            # The upstream API rounds the reported relative matrix to six decimals.
            u,sv,v = np.linalg.svd(np.asarray(rel) @ np.asarray(spec["rotation"]))
            rot = (u @ v).tolist()
            require(max(abs(sv-1)) < 2e-5 and manufacture.rotation(rot), "invalid composition")
        dims = row["bbox_mm"]
        require(len(dims) == 3 and all(number(v) and v>0 for v in dims), "candidate bounds")
        fits = row["fits"] is True and all(a <= b + 1e-5 for a,b in zip(dims,spec["usable_mm"]))
        poses[name] = dict(id=name, rank=row["rank"], rotation=rot, fits=fits,
                           bed_mm2=row["bed_contact_mm2"], support_mm3=row["support_volume_mm3"])
    require(CURRENT in poses, "current posture omitted")
    return poses


def measure(part, ctx, path, rechecks=1):
    """Explicit live call only. All passes consume the same private STEP snapshot."""
    require(type(rechecks) is int and 1 <= rechecks <= 32, "rechecks must be 1..32")
    src, spec = _binding(part, ctx)
    with TemporaryDirectory(prefix="simplecam-rotation-") as directory:
        tmp = Path(directory)/"source.step"
        tmp.write_bytes(src.read_bytes())
        require(sha(tmp) == spec["source_sha256"], "source changed during snapshot")
        request = dict(spec, file=str(tmp))
        result = manufacture.live(dict(request, rank_orientations=True))
        poses = _poses(result["raw"],spec)
        ids = [CURRENT] + [k for k,p in poses.items() if k != CURRENT and p["fits"]][:rechecks]
        checks = {}
        for key in ids:
            rot = poses[key]["rotation"]
            full = manufacture.live(dict(request, rotation=rot))
            require(result["engine"] == full["engine"], "engine changed between runs")
            checks[key] = dict(rotation=rot, raw=full["raw"])
        require(sha(src) == sha(tmp) == spec["source_sha256"], "source drift")
    data = dict(schema=SCHEMA, binding=spec, engine=result["engine"], ranking=result["raw"],
                checks=checks, rechecks=rechecks, physical_release=False)
    save(path,data)
    return dict(file=str(Path(path).resolve()), sha256=sha(path), engine=result["engine"])


def _axes(limits, rot):
    """Signed direction cosines in print Z. Axes are given in the source file frame."""
    values={}
    failures=[]
    for group in ("faces","loads"):
        for label,rule in limits.get(group,{}).items():
            v=rule["axis"]
            require(len(v)==3 and all(number(x) for x in v) and np.linalg.norm(v)>0,"invalid axis")
            z=float(np.dot(rot[2], v)/np.linalg.norm(v))
            name=group+"."+label
            values[name]=z
            if group=="loads":
                hi=rule["max_abs_z"]
                require(set(rule)=={"axis","max_abs_z"} and number(hi) and 0<=hi<=1,"invalid load constraint")
                if abs(z)>hi+1e-9:failures.append(name)
            else:
                lo,hi=rule["z_range"]
                require(set(rule)=={"axis","z_range"} and number(lo) and number(hi) and -1<=lo<=hi<=1,
                        "invalid face constraint")
                if z<lo-1e-9 or z>hi+1e-9:failures.append(name)
    return values, failures


def _decision(row, measured, spec, limits):
    raw=measured["raw"]
    require(np.allclose(np.asarray(measured["rotation"]),row["rotation"],rtol=0,atol=1e-9)
            and manufacture.rotation(measured["rotation"]) and raw["path"]==spec["id"],"recheck pose mismatch")
    m=manufacture.verify(raw,spec)
    require("orientations" not in m and m["source"]["measured_as"]=="brep","full B-Rep check required")
    bed=m["bed"]["contact_area_mm2"]
    support=m["support_volume"]["estimated_support_volume_mm3"]
    contact=m["support_volume"]["support_contact_mm2"]
    dims=m["build_volume"]["bbox_mm"]
    require(len(dims)==3 and all(number(n) and n>0 for n in dims)
            and all(number(n) and n>=0 for n in (bed,support,contact)),"incomplete measurements")
    warnings=Counter(x["code"]for x in raw["findings"]if x["severity"]=="warning")
    errors=[x["code"]for x in raw["findings"]if x["severity"]=="error"]
    axes, failed=_axes(limits,row["rotation"])
    pending=[]
    if raw["status"]=="failed" or errors:failed.append("full_dfm_error")
    if m.get("partial") is not False or m.get("partial_sections"):pending.append("incomplete_measurements")
    if any(v>b+1e-5 for v,b in zip(dims,spec["usable_mm"])):failed.append("outside_usable_volume")
    if bed<=0 or warnings["no_bed_contact"]:
        pending.append("bed_model_conflict" if row["bed_mm2"]>0 else "no_direct_bed")
    if bed<limits.get("min_bed_mm2",0):failed.append("bed_area")
    if support>limits.get("max_support_mm3",support):failed.append("support_volume")
    if dims[2]>limits.get("max_height_mm",dims[2]):failed.append("height")
    if support>0 and limits.get("support_free"):failed.append("support_required")
    status="blocked" if failed else "unknown" if pending else "warning" if warnings else "pass"
    # Never trade a new process exception for a scalar benefit.
    return dict(id=row["id"],status=status,rotation=row["rotation"],reasons=failed+pending,
                full_sha256=digest(raw),warnings=dict(warnings),errors=errors,axis_z=axes,
                screen_bed_mm2=row["bed_mm2"],bed_mm2=bed,support_mm3=support,
                contact_mm2=contact,height_mm=dims[2],bbox_mm=dims)


def _dominates(a,b):
    # Compare only the same fully screened objectives. Tie on all keeps the baseline.
    def costs(t):
        return [t["support_mm3"],t["contact_mm2"],t["height_mm"],-t["bed_mm2"]]
    return (Counter(a["warnings"])<=Counter(b["warnings"]) and
            all(x<=y for x,y in zip(costs(a),costs(b))) and
            (costs(a)!=costs(b) or a["warnings"]!=b["warnings"]))


def _evaluate(part,ctx,options,budget):
    require(set(options)<={"evidence","faces","loads","min_bed_mm2","max_support_mm3",
                           "max_height_mm","support_free"},"unknown orientation setting")
    for k in ("min_bed_mm2","max_support_mm3","max_height_mm"):
        if k in options:require(number(options[k]) and options[k]>=0,"invalid "+k)
    require(isinstance(options.get("support_free",False),bool),"support_free must be boolean")
    src,spec=_binding(part,ctx)
    ref=options.get("evidence")
    if ref is None and ctx.get("orientation_live") is True:
        dst=ctx["out"]/"orientation"/(digest([spec,budget])+".json")
        ref=measure(part,ctx,dst,budget)
    require(ref,"missing evidence, run measure()")
    path=ctx["root"]/ref["file"]
    require(sha(path)==ref["sha256"],"evidence hash changed")
    body=read(path)
    require(body["schema"]==SCHEMA and body["binding"]==spec and body["engine"]==ref["engine"]
            and body["physical_release"] is False,"wrong part, preset, rotation or engine")
    poses=_poses(body["ranking"],spec)
    n=body["rechecks"]
    require(type(n) is int and 1<=n<=32,"invalid recheck budget")
    others=[k for k,v in poses.items() if k!=CURRENT and v["fits"]]
    ids=[CURRENT]+others[:n]
    require(set(body["checks"])==set(ids) and len(ids)>=1+min(len(others),budget),
            "incomplete recheck coverage")
    checks={k:_decision(poses[k],body["checks"][k],spec,options) for k in ids}
    base=checks[CURRENT]
    if part.get("support_removable") is False and base["support_mm3"]>0:
        base["status"]="blocked"
        base["reasons"].append("trapped_support")
    valid=[x for x in checks.values() if x["status"] in ("pass","warning")]
    front=[x for x in valid if not any(_dominates(y,x) for y in valid)]
    proposal=None
    if base["status"]=="blocked" or (base["status"]!="unknown" and CURRENT not in [x["id"] for x in front]):
        eligible=[x for x in front if x["id"]!=CURRENT and Counter(x["warnings"])<=Counter(base["warnings"])
                  and (base["status"]=="blocked" or _dominates(x,base))]
        if eligible:
            choice=eligible[0]
            proposal=dict(id=choice["id"],rotation=choice["rotation"],source_sha256=spec["source_sha256"],
                          previous_rotation=spec["rotation"],review=["support_access","first_layer","fits",
                          "assembly","load_direction","slice"],auto_apply=False)
    require(sha(path)==ref["sha256"] and sha(src)==spec["source_sha256"],"input changed")
    return dict(evidence=ref,screen=list(poses.values()),checks=checks,pareto=[x["id"] for x in front],
                unchecked=[k for k in poses if k not in checks],proposal=proposal,
                current_status=base["status"],status=base["status"])


def analyze(case,ctx):
    """Inspect one or more selected parts. A rejected alternative never vetoes the current route."""
    out={};findings=[]
    try:
        cfg=case["closure"]["orientation"]
        targets=cfg["parts"]
        budget=cfg.get("rechecks",1)
        require(set(cfg)<={"parts","rechecks"} and isinstance(targets,dict) and targets
                and type(budget) is int and 1<=budget<=32,"provide parts and recheck budget (1..32)")
    except (ValueError,KeyError,TypeError,AttributeError) as e:
        findings.append(item("make","@orientation","unknown","orientation.input",str(e),"指定要复核的定制件。"))
        targets={}
    for key,opt in targets.items():
        try:
            row=_evaluate(ctx["parts"][key],ctx,opt,budget)
            out[key]=row
            base=row["checks"][CURRENT]
            note=f"筛查 {len(row['screen'])} 个方向，完整复验 {len(row['checks'])} 个。原方向贴床 {base['bed_mm2']:.4g} mm²。"
            if base["reasons"]:note+=" / ".join(base["reasons"])
            findings.append(item("make",key,base["status"],"orientation.current",note,
                "保留当前方向的原始警告。候选改向后重验支撑可拆性、层向受力、配合、装配和切片。",
                parts=[key],proposal=row["proposal"]))
        except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError,subprocess.SubprocessError,
                np.linalg.LinAlgError) as e:
            findings.append(item("make",key,"unknown","orientation.evidence",str(e)[:220],
                "检查几何、打印姿态、工艺和测量绑定，重新生成候选与完整检查。",parts=[key]))
    return dict(schema="simplecam.orientation/1",status=max((r["status"] for r in findings),
                key=STATES.index,default="unknown"),findings=findings,parts=out,physical_release=False)
