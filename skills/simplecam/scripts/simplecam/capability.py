"""Manufacturer data, explicit settings and measured evidence have distinct authority."""
from pathlib import Path
from .common import digest, read, require, item, number

CATALOG = Path(__file__).resolve().parents[2] / "assets" / "bambu.json"


def library():
    return read(CATALOG)["models"] if CATALOG.is_file() else {}


def profile(machine):
    models = library()
    model = machine["model"]
    # Do not conflate combos, case variants, or single/dual tool envelopes.
    spec = models.get(model, {})
    settings = {"process":"fdm", "inset_mm":0, **machine}
    notes, sources = [], {}
    def flag(status, code, text, action):
        notes.append(item("make", "@machine", status, code, text, action))
    if not spec:
        flag("warning","device.custom","型号不在当前目录中。","核对自定义设备的空间、喷嘴与材料配置。")
    if settings["process"] != "fdm":
        flag("unknown","process.unsupported","未接入此制造工艺。","交给对应工艺适配器。")
        return settings,notes
    modes=spec.get("build_modes_mm") or {}
    mode=settings.setdefault("mode",spec.get("default_mode"))
    if mode and modes:
        if mode not in modes or mode in ("union","total","combined"):
            flag("blocked","device.mode","未识别喷头组合或使用了联合包络。","选择资料中可供本零件使用的喷头。")
        else:
            spec={**spec,"build_mm":modes[mode]}
        if mode=="dual_intersection" and spec.get("source_conflicts"):
            flag("warning","device.conflict","双头共用高度的来源有差异，按保守值。","复核实际组合及切片器限制。")
    elif mode and mode!=spec.get("default_mode"):
        flag("unknown","device.mode","缺少该工作模式的制造范围。","核对所选喷头适用区域。")
    for k in ("build_mm","nozzle_mm","layer_mm"):
        v = machine.get(k)
        sources[k] = "case" if v is not None else "catalog" if spec.get(k) is not None else "unknown"
        if v is None:
            v = spec.get(k)
        settings[k] = v
        if v is None:
            flag("unknown","device.missing."+k, f"未提供 {k}。","补充当前工艺预设或查明设备参数。")
        elif k == "build_mm":
            require(len(v)==3 and all(number(x) and x>0 for x in v), "invalid build_mm")
            if spec.get(k) and any(x>y for x,y in zip(v,spec[k])):
                flag("blocked","device.envelope","声明的成型范围超过机型资料。","核对喷头模式与成型范围。")
        else:
            require(number(v) and v>0, "invalid "+k)
    inset = settings["inset_mm"]
    require(number(inset) and inset>=0, "invalid inset")
    build, n, h = (settings[k] for k in ("build_mm","nozzle_mm","layer_mm"))
    if n and spec.get("supported_nozzles_mm") and n not in spec["supported_nozzles_mm"]:
        flag("unknown","device.nozzle","目录没有证实该喷嘴配置。","核对喷嘴及适配工艺。")
    if sources["nozzle_mm"]=="catalog":
        flag("warning","device.default","使用资料中的出厂喷嘴。","确认实际安装的喷嘴。")
    ratio = spec.get("recommended_layer_nozzle_ratio")
    if n and h and ratio and not ratio[0]*n-1e-8<=h<=ratio[1]*n+1e-8:
        flag("warning","process.recommended",f"层高超出资料建议的喷嘴直径比例 {ratio}。","复核预设与打印精度。")
    if n and h and h>=n:
        flag("warning","process.layer","层高达到或超过喷嘴直径。","核对切片器允许的层高范围。")
    if build:
        require(min(build[:2])>2*inset, "no usable plate after inset")
    for key,value in machine.get("tolerances",{}).items():
        require(number(value) and value>=0, f"invalid tolerance {key}")
    from .rulebase import screens
    limits=screens(n,h)
    # Only the selected device contributes to this snapshot.
    settings.update(sources=sources, spec_hash=digest(spec), evidence=spec.get("evidence",{}),
                    references=spec.get("sources",{}), limits={k:spec.get(k) for k in ("max_nozzle_c","max_bed_c","materials")},
                    usable_mm=[build[0]-2*inset,build[1]-2*inset,build[2]] if build else None,
                    wall_screen_mm=limits['wall_mm'],floor_screen_mm=limits['floor_mm'])
    return settings, notes


def constraints(case, cfg):
    items = []
    for p in case["parts"]:
        if p["stock"]:
            continue
        name=p["id"]
        def mark(status, code, why, action):
            items.append(item("make",name,status,code,why,action,parts=[name]))
        dims=p.get("bounds_mm")
        limit=cfg["usable_mm"]
        if dims is None:
            mark("unknown","design.bounds","缺少打印姿态下的包络。","给出定向后的尺寸或执行几何预检。")
        else:
            require(len(dims)==3 and all(number(x) and x>0 for x in dims), "bad bounds_mm "+name)
            if limit and any(x>y+1e-5 for x,y in zip(dims,limit)):
                mark("blocked","design.envelope",f"当前方向 {dims} 超出可用范围 {limit}。","检查重定向、拆件及新增接缝的固定。")
        if not p.get("material"):
            mark("unknown","design.material","未选耗材。","先选择材料并核对工艺。")
        elif cfg["limits"]["materials"] and str(p["material"]).casefold() not in {
                m.casefold()for m in cfg["limits"]["materials"]}:
            mark("unknown","device.material","设备资料未列明这种材料或牌号。","按喷头、板面及厂商资料核实，不能由名称推断兼容。")
        if p.get('bed_c') is not None:
            require(number(p['bed_c']),'invalid bed temperature')
            high=cfg['limits']['max_bed_c']
            if high and p['bed_c']>high:
                mark('blocked','device.bed','工件热床设定超过设备上限。','检查实际板面、设备与材料预设。')
        if p.get("temp_c") is not None:
            require(number(p["temp_c"]),"invalid requested temperature")
            maximum=cfg["limits"]["max_nozzle_c"]
            if maximum and p["temp_c"]>maximum:
                mark("blocked","device.temperature","材料工艺要求超过设备标称喷嘴温度上限。","更换材料或设备。")
        for field,budget in (("wall_mm","wall_screen_mm"),("floor_mm","floor_screen_mm")):
            if field in p:
                v=p[field]
                require(number(v) and v>0, "bad "+field)
                if cfg[budget] and v<cfg[budget]-1e-8:
                    mark("blocked","design."+field,f"{v} mm 低于筛查值 {cfg[budget]} mm。","增厚、调整摆放或在设备支持范围内更换工艺，复核关联接口。")
                    items[-1].update(issue_id=field,proof=dict(id=field,feature=None,source='screen',op='min',
                        method='declaration',value=v,unit='mm',limit=cfg[budget],status='blocked',coverage='declared'))
        if p.get("support_removable") is False:
            mark("blocked","design.trapped","支撑无法取出。","调整拆件面或改变打印方向。")
    return items
