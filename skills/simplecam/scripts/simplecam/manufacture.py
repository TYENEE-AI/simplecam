"""STEP input, source-bound Text-to-CAD measurements and optional live recheck."""
import importlib.util
import json
import os
import sys
import subprocess
from pathlib import Path
from .common import digest, number, item, read, require, sha, save


def interpreter():
    if os.getenv("SIMPLECAM_CAD_PYTHON"):
        return os.environ["SIMPLECAM_CAD_PYTHON"]
    if all(importlib.util.find_spec(k) for k in ("cad","build123d","cad.build123d")):
        return sys.executable
    for base in sorted((Path.home()/".cache/cad/base").glob("*")):
        py=base/"Scripts/python.exe"
        if py.is_file() and (base/"Lib/site-packages/build123d").is_dir() and (base/"Lib/site-packages/cad").is_dir():
            return str(py)
        py=base/"bin/python"
        if py.is_file() and any((pkg/"cad").is_dir() and (pkg/"build123d").is_dir()
                                for pkg in base.glob("lib/python*/site-packages")):
            return str(py)
    raise ValueError("请设置 SIMPLECAM_CAD_PYTHON 为带 cad 和 build123d 的 Python。")


def rotation(m):
    if not isinstance(m,list) or len(m)!=3 or not all(len(row)==3 and all(map(number,row)) for row in m):
        return False
    a,b,c=m
    return (all(abs(sum(x*x for x in row)-1)<1e-5 for row in m)
            and abs(sum(a[i]*b[i] for i in range(3)))<1e-5
            and all(abs(c[i]-(a[i-2]*b[i-1]-a[i-1]*b[i-2]))<1e-5 for i in range(3)))


def live(request):
    worker=Path(__file__).with_name("worker.py")
    # These errors become part of shareable reports. Never echo the command or worker logs.
    try:
        result=subprocess.run([interpreter(),"-I","-B",str(worker)],input=json.dumps(request).encode(),
                              capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        raise ValueError("DFM 检查超过 300 秒，请核对模型复杂度和可用资源后重试。") from None
    except (OSError, subprocess.SubprocessError):
        raise ValueError("无法启动 DFM 检查，请核对 SIMPLECAM_CAD_PYTHON、执行权限和依赖。") from None
    if result.returncode:
        raise ValueError(f"DFM 检查失败（退出码 {result.returncode}），请核对解释器、STEP 和工艺预设。")
    return json.loads(result.stdout)


def verify(raw, spec):
    require(raw["status"] in ("ok","failed"),raw.get("reason") or "DFM not checked")
    m=raw["measurements"]
    settings=m["rules"]["context"]
    require(m["process"]=="printing" and m["technology"]=="fdm","unexpected DFM process")
    require(settings["material"].lower()==spec["material"].lower() and
            settings["nozzle"]==spec["nozzle_mm"] and settings["layer_height"]==spec["layer_mm"]
            and m["build_volume"]["volume_mm"]==spec["build_mm"],"DFM preset mismatch")
    errors=any(x["severity"]=="error" for x in raw["findings"])
    require((raw["status"]=="ok")==bool(raw["ok"]) and (not errors or raw["status"]=="failed"),
            "inconsistent DFM status")
    return m


def inspect(p, ctx, rerun=False):
    key=p["id"]
    def row(state, code, detail, action, **more):
        return item("make",key,state,code,detail,action,parts=[key],**more)
    try:
        cfg=ctx["profile"]
        path=ctx["root"]/p["file"]
        h=sha(path)
        require(h==p["sha256"].lower(),"source hash differs")
        if p["stock"]:
            return [],{}
        require(cfg["process"]=="fdm","unsupported process")
        require(rotation(p["rotation"]),"supply a right-handed print rotation")
        spec={"source_sha256":h, "rotation":p["rotation"],"material":p["material"],
              **{k:cfg[k] for k in ("nozzle_mm","layer_mm","build_mm")}}
        require(all(spec.values()),"incomplete process")
        if rerun:
            require(path.suffix.lower() in (".stp",".step"),"live DFM expects STEP")
            payload=live(dict(spec,id=key,file=str(path.resolve())))
            payload["binding"]=spec
            require(sha(path)==h,"source changed while checking")
            raw=payload["raw"]
            dst=ctx["out"]/"dfm"/(digest([spec,key,payload["engine"],raw])+".json")
            save(dst,payload)
            ref=dict(spec,file=str(dst.resolve()),sha256=sha(dst),engine=payload["engine"])
        else:
            ref=p.get("dfm",{})
            require(ref, "no DFM record")
            require(all(ref[k]==v for k,v in spec.items()),"source, print orientation or process changed")
            src=ctx["root"]/ref["file"]
            require(sha(src)==ref["sha256"].lower(),"DFM hash differs")
            obj=read(src)
            raw=obj.get("raw",obj)
            if "binding" in obj:
                require(obj["binding"]==spec,"measurement binding differs")
            elif ctx.get("strict_dfm"):
                # Old engines emitted flat reports. They require a separate, pre-existing
                # approved job record, not a pose copied from the new incoming request.
                proof=ref.get("archive",{})
                anchor=ctx["root"]/proof["file"]
                require(sha(anchor)==proof["sha256"],"legacy job archive changed")
                old=next((t for t in read(anchor)["parts"] if t["id"]==key),None)
                require(old and old.get("sha256")==h and old.get("rotation")==p["rotation"] and
                        old.get("material")==p["material"] and
                        all(old["dfm"].get(k)==ref[k] for k in (*spec,"sha256","engine")),
                        "legacy DFM lacks original pose or process")
        if raw.get("path")!=key:
            # Repeated occurrences may share a definition, never an unbound record.
            definition=ref.get("definition_id")
            owner=ctx["parts"].get(definition)
            require(not rerun and definition and raw.get("path")==definition and owner
                    and not owner["stock"] and owner["sha256"]==h
                    and owner["material"]==p["material"] and owner["rotation"]==p["rotation"]
                    and obj.get("binding")==spec and sha(ctx["root"]/owner["file"])==h,
                    "measurement refers to another part or process")
        m=verify(raw,spec)
        box=m["build_volume"]["bbox_mm"]
        if p.get("bounds_mm"):
            require(len(box)==3 and all(abs(x-y)<0.05 for x,y in zip(box,p["bounds_mm"])), "DFM envelope mismatch")
        rows=[]
        for x in raw["findings"]:
            if x["severity"] in ("error","warning"):
                rows.append(row("blocked" if x["severity"]=="error" else "warning",x["code"],
                                x["message"],x.get("hint") or "复核定向几何和切片。",
                                feature={k:x.get(k) for k in ("location","value","limit","unit","refs","source")}))
        if m.get("partial"):
            rows.append(row("unknown","dfm.partial","部分特征未检查。","查明未覆盖位置。"))
        if raw["status"]=="failed" and not any(x["status"]=="blocked" for x in rows):
            rows.append(row("blocked","dfm.failed",raw["summary"],"按 DFM 错误回改。"))
        if not rows:
            rows.append(row("pass","dfm.measured","当前姿态的 DFM 未报告错误。","进入切片预览。"))
        ctx.setdefault('oriented_dfm',{})[key]=dict(engine=ref.get('engine'),sha256=ref['sha256'],data=m)
        return rows,{"dfm":ref,"bounds_mm":box,"summary":raw["summary"]}
    except (OSError,KeyError,TypeError,ValueError,subprocess.SubprocessError) as e:
        return [row("unknown","source.identity" if p["stock"] else "dfm.missing",str(e),
                    "确认原始几何与来源。" if p["stock"] else "提供有效的 STEP、姿态与预设后按零件重新检查。")],{}
