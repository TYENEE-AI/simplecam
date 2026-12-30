"""Offline FDM setup and read-only projections of the review engine's results."""
from pathlib import Path
import json
import re

from . import capability, rulebase
from .common import QUESTIONS, STATES, digest, number, read, require

_UI = Path(__file__).resolve().parents[2] / "assets" / "ui"
_PROFILE = "simplecam.profile/1"
_TOLERANCES = {"printed", "stock", "offset", "face"}


def _object(value):
    data = value if isinstance(value, dict) else read(value)
    require(isinstance(data, dict), "需要 JSON 对象")
    return data


def _label(value):
    return (isinstance(value, str) and value and value == value.strip() and len(value) <= 96
            and not re.search(r'[\x00-\x1f\x7f]', value))


def load_profile(source):
    """A setup page may supply assumptions, never calibration or proof of manufacture."""
    data = _object(source)
    require(set(data) == {"schema", "machine", "material", "calibrated"}
            and data["schema"] == _PROFILE and data["calibrated"] is False,
            "需要未标定的 simplecam.profile/1 配置。实测数据请通过 calibrate 入库。")
    m = data["machine"]
    fields = {"model", "process", "build_mm", "nozzle_mm", "layer_mm", "inset_mm", "plate", "tolerances"}
    require(isinstance(m, dict) and set(m) in (fields, fields | {"mode"}) and m["process"] == "fdm",
            "请重新导出完整的 FDM 配置。")
    require(all(map(_label, (m["model"], m["plate"], data["material"]))),
            "请填写设备、打印板和材料名。")
    model = capability.library().get(m["model"])
    if model:
        require(_label(m.get("mode")) and m["mode"] in model["build_modes_mm"], "请核对机型与喷头模式。")
    else:
        require("mode" not in m, "自定义设备请直接填写可用成型尺寸。")
    require(isinstance(m["build_mm"], list) and len(m["build_mm"]) == 3
            and all(number(x) and x > 0 for x in m["build_mm"]), "请填写有效的成型尺寸。")
    require(all(number(m[k]) for k in ("layer_mm", "nozzle_mm", "inset_mm"))
            and 0 < m["layer_mm"] < m["nozzle_mm"] and 0 <= 2*m["inset_mm"] < min(m["build_mm"][:2]),
            "层高须小于喷嘴直径，请同时核对每侧留边。")
    require(isinstance(m["tolerances"], dict) and set(m["tolerances"]) == _TOLERANCES
            and all(number(t) and t > 0 for t in m["tolerances"].values()),
            "请给出正数公差试算值。")
    _, notes = capability.profile(m)
    for note in notes:
        require(note["status"] != "blocked", note["detail"])
    return data


def _write(out, kind, title, data):
    out = Path(out)
    require(out.suffix.lower() == ".html", "请选择 .html 输出文件")
    asset = lambda name: (_UI / name).read_text(encoding="utf-8")
    # Insert data last. Inert JSON must never terminate its own script element.
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    raw = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    scripts = ["geometry.js", "report.js"] if kind == "report" else ["setup.js"]
    html = (asset("page.html").replace("{{title}}", title).replace("{{body}}", asset(kind+".html"))
            .replace("{{style}}", asset("style.css"))
            .replace("{{script}}", "\n".join(asset(n) for n in scripts)).replace("{{data}}", raw))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return dict(html=str(out), physical_release=False)


def setup(out, *, initial=None):
    """Export an editable JSON setup form. No CAD dependencies or local server."""
    models = capability.library()
    fields = ("build_modes_mm", "default_mode", "materials", "nozzle_mm",
              "recommended_layer_nozzle_ratio", "supported_nozzles_mm")
    catalog = {k: {n: v[n] for n in fields if n in v} for k, v in models.items()}
    config = load_profile(initial if initial is not None else _UI.parent / "examples" / "profile.json")
    return _write(out, "setup", "制造条件", dict(config=config, catalog=catalog, factors=rulebase.screens(1, 1)))


def _verified(value):
    doc = _object(value)
    require(doc.get("schema") == "simplecam.report/1" and doc.get("physical_release") is False
            and doc.get("stage") in ("check", "plan") and isinstance(doc.get("findings"), list)
            and isinstance(doc.get("questions"), dict) and set(doc["questions"]) == set(QUESTIONS)
            and isinstance(doc.get("parts"), dict) and isinstance(doc.get("profile"), dict)
            and all(isinstance(i, dict) and i.get("status") in STATES and i.get("question") in QUESTIONS
                    for i in doc["findings"])
            and doc.get("report_sha256") == digest({k:v for k,v in doc.items() if k != "report_sha256"}),
            "报告不完整、已变更或版本不受支持。请重新运行 plan 或 check。")
    return doc


def _select(doc, *keys):
    return {k: doc[k] for k in keys if k in doc}


def _preview(case, doc):
    # Only dereference explicitly supplied trusted case files, never paths in report.json.
    parts = {k: _select(row, "stock", "material", "bounds_mm")
             for k, row in doc["parts"].items()}
    if case is None:
        return parts, {}, []
    obj = _object(case)
    require(digest(obj) == doc["case_sha256"], "案例和报告的版本不一致，请提供生成报告时使用的案例。")
    root = Path.cwd() if isinstance(case, dict) else Path(case).resolve().parent
    remaining = 32_000_000
    for row in obj["parts"]:
        part = parts.get(row["id"])
        if part is None:
            continue
        if row.get("file"):
            try:
                from .geometry import step_shape
                from .view3d import mesh
                require(not str(row["file"]).replace("\\", "/").startswith("//"), "local STEP only")
                require(remaining > 0, "preview limit")
                arrays = mesh(step_shape(row, root))
                remaining -= sum(map(len, arrays))
                require(remaining >= 0, "preview limit")
                part["mesh"] = arrays
            except Exception:
                # No replacement solid is inferred from bounds on a read/tessellation failure.
                part["unavailable"] = True
        elif row.get("geometry") == "box" and row.get("aabb_mm"):
            part["box"] = row["aabb_mm"]
    centers, dimensions = {}, []
    for fit in obj.get("fits", []):
        param = fit.get("parameter") or {}
        index, values = param.get("index"), fit.get("values_mm") or []
        if type(index) is int and 0 <= index < len(values) and number(values[index]):
            dimensions.append(dict(_select(param, "part", "name"), interface=fit["id"], mm=values[index]))
        for f in fit.get("features", []):
            point = f.get("center")
            if f.get("part") in parts and isinstance(point, list) and len(point) == 3 and all(map(number, point)):
                centers.setdefault(fit["id"], []).append(_select(f, "part", "center", "mm"))
    return parts, centers, dimensions


def _assignments(doc):
    return [_select(a, "part", "name", "interfaces", "old_mm", "new_mm")
            for a in doc.get("edits", {}).get("assignments", [])]


def _compare(doc, previous, dimensions):
    pair = doc.get("closure", {}).get("paired")
    before, edits, budgets = None, [], []
    if previous is not None:
        before = _verified(previous)
        require(before["project"] == doc["project"], "两份报告属于不同项目，无法对照。")
        if not pair or doc.get("changes", {}).get("previous_sha256") != before["report_sha256"]:
            from .comparison import compare
            pair = compare(before, doc)
        for a in _assignments(before):
            for current in dimensions:
                if (current["interface"] in a.get("interfaces", []) and current.get("name") == a.get("name")
                        and current.get("part") == a.get("part") and number(a.get("old_mm"))):
                    edits.append(dict(current, old_mm=a["old_mm"]))
        def fits(report):
            return {(f["target"], tuple(f.get("parts", []))): f for f in report["findings"]
                    if f.get("budget_mm") and f["question"] == "fit"}
        latest = fits(doc)
        for key, old in fits(before).items():
            new = latest.get(key)
            if new and (new["budget_mm"] != old["budget_mm"] or new["status"] != old["status"]):
                fields = ("budget_mm", "status")
                budgets.append(dict(target=key[0], parts=key[1], before=_select(old, *fields), after=_select(new, *fields)))
    if not pair:
        return None
    return dict(before=_select(before, "revision", "stage", "questions", "report_sha256") if before else None,
                changes=[_select(c, "key", "before", "after", "change") for c in pair["changes"]],
                edits=edits, budgets=budgets,
                missing=pair.get("missing_stages", []), missingTravel=bool(pair.get("missing_prior_travel")))


def report(report, out, *, case=None, previous=None):
    """Render existing evidence. Supplying a trusted case opts in to embedding its geometry."""
    doc = _verified(report)
    parts, centers, dimensions = _preview(case, doc)
    data = _select(doc, "project", "revision", "stage", "version", "questions", "report_sha256")
    data.update(parts=parts, centers=centers, comparison=_compare(doc, previous, dimensions), edits=_assignments(doc),
                process=_select(doc["profile"], "model", "mode", "nozzle_mm", "layer_mm", "usable_mm", "plate"),
                handoff=_select(doc.get("handoff", {}), "stage", "next", "steps", "system_blockers"),
                findings=[_select(f, "status", "target", "question", "code", "detail", "action", "parts",
                                  "issue_id", "pair", "budget_mm", "interval") for f in doc["findings"]])
    result = _write(out, "report", "制造与装配", data)
    return dict(result, report_sha256=doc["report_sha256"],
                previews=sum("mesh" in p or "box" in p for p in parts.values()),
                unavailable=[k for k, p in parts.items() if p.get("unavailable")])
