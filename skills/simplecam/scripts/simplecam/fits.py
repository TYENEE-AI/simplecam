"""Diametral, linear and two-pin assembly budgets in mm, before and after CAD."""
import math
from .common import item, key_by_id, number, require


def interval(op, parts, dev, table, gauging=None):
    members=op["parts"]
    model=op["model"]
    dims=op.get("values_mm")
    if model=="manual" or not dims:
        return {}
    require(len(dims)==2 and all(map(number,dims)),"bad interface dimensions")
    if "min_mm" in op:
        require(number(op["min_mm"]), "invalid lower fit limit")
    ceiling=op.get("max_mm")
    require(ceiling is None or number(ceiling), "invalid upper fit limit")
    if model=="pair":
        require(len(members)==2 and min(dims)>0,"expected hole and shaft diameters")
        terms=["stock" if parts[k]["stock"] else "printed" for k in members]
        # A centre offset e consumes e on the tight side, i.e. 2e diametrally.
        tight=2*dev["offset"]
    elif model=="chain":
        terms=op["terms"]
        require(terms and all(k in ("face","stock","printed") for k in terms),"incomplete size chain")
        tight=0
    elif model=="pitch":
        uses=op["uses"]
        require(len(set(uses))==len(uses)==2 and op["pitch_mm"]>0,"two linked, distinct pins required")
        require(all(not parts[k]["stock"] for k in members),"pitch budget assumes printed pairs")
        pairs=[table[i] for i in uses]
        require(all(p["model"]=="pair" and p["values_mm"]==dims and set(p["parts"])<=set(members) for p in pairs),
                "two pins must refer to matching diameters")
        if all(len(p.get("features",[]))==2 for p in pairs):
            for i in (0,1):
                distance=math.dist(*(p["features"][i]["center"] for p in pairs))
                require(abs(distance-op["pitch_mm"])<1e-5,"pitch does not match centres")
        else:
            return {}
        terms=["printed"]*2
        tight=2*dev["printed"]
    else:
        return {}
    spread=sum(dev[k] for k in terms)
    if gauging:
        if model=='pair':
            spread+=sum(gauging['costs'].get(op['id'],[]))
        elif model=='pitch':
            chain=gauging['chains'].get(op['id'],{})
            spread+=chain.get('size',0.)
            tight+=chain.get('pitch',0.)
    a,b=dims
    floor=op.get("min_mm",0)
    return dict(nominal=round(a-b,6), low=round(a-b-spread-tight,6),high=round(a-b+spread,6),
                min_allowed_mm=floor,max_allowed_mm=ceiling,
                first_min_mm=round(b+floor+spread+tight,6),
                first_max_mm=round(b+ceiling-spread,6) if ceiling is not None else None,
                terms=terms)


def check(case,ctx):
    table=key_by_id(case.get("fits",[]))
    parts=ctx["parts"]
    dev=ctx["profile"].get("tolerances",{})
    rows=[]
    for key,op in table.items():
        members=op["parts"]
        require(members and set(members)<=parts.keys(), "unknown fit member "+key)
        choose=op.get("hold",[])
        require(set(choose)<=set(members),"hold outside interface")
        def mark(state, code, text, action, **kw):
            if choose:
                kw.setdefault("affected",list(choose))
            rows.append(item("fit",key,state,code,text,action,parts=list(members),**kw))
        if choose:
            mark("blocked","fit.unresolved",op.get("note") or "连接条件尚未解决。",
                 "保留原接口，将配合问题退回设计并复核相邻件。",affected=choose)
        hashes=op.get("source_hashes")
        if hashes and (set(hashes)!=set(members) or any(parts[k].get("sha256")!=h for k,h in hashes.items())):
            mark("unknown","fit.stale","配合所引用的实体版本已变。","重新绑定特征并复测。")
            continue
        try:
            val=interval(op, parts, dev, table,ctx.get('gauging'))
        except KeyError:
            val={}
        if not val:
            mark("unknown","fit.data","缺少尺寸、偏差或可计算的接口模型。","补充几何基准、实物数据或专用连接说明。")
            continue
        low,high=val["low"],val["high"]
        smallest,largest=val["first_min_mm"],val["first_max_mm"]
        no_limits="min_mm" not in op
        if largest is not None and smallest>largest:
            state,code,why,action="blocked","fit.empty","可行尺寸区间为空。","调整工艺精度、改为浮动定位或更改连接，不得只放大孔。"
        elif val["nominal"]<val["min_allowed_mm"] or (val["nominal"]==0 and no_limits) or (
                largest is not None and val["nominal"]>val["max_allowed_mm"]):
            state,code,why,action="blocked","fit.nominal","名义尺寸不满足接口要求。","检查孔、轴与中心距，压配须另给允许范围。"
        elif low<val["min_allowed_mm"] or (low==0 and no_limits) or (largest is not None and high>val["max_allowed_mm"]):
            # Assumed uncertainty does not establish measured manufacturing error.
            state="blocked" if not no_limits or largest is not None else "warning"
            code,why,action="fit.margin","偏差情景可能越界。","调整定制件参数或验证偏差范围，安排同方向局部试片。"
        elif no_limits or (largest is None and op.get("kind")!="avoid"):
            state,code,why,action="unknown","fit.limits","尚未定义完整的功能上下限。","确认紧侧余量与允许松旷，先试片。"
        else:
            state,code,why,action="pass","fit.budget","试算满足所声明的尺寸范围。","按方向实测首件，复核形位和止退。"
        mark(state,code,why,action,budget_mm=val,basis=op.get("geometry_evidence","declared"))
        if (op.get("kind") in ("spline","gear_mesh","thread_engagement","keyway")
                or op.get("requires_profile")):
            mark("unknown","fit.profile","尺寸差只能检查局部包络，不能验证啮合轮廓或传动。",
                 "核对双方实际轮廓、轴向定位、锁紧和传扭证据。")
    return rows
