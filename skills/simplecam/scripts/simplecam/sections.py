"""Verify declared STEP boundaries locally, independently of tolerance arithmetic."""
from .common import item, require, number
from .geometry import step_shape, vec


def probe(case, ctx):
    cache={}
    def inside(pid,xyz):
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.TopAbs import TopAbs_IN,TopAbs_OUT
        from OCP.gp import gp_Pnt
        if pid not in cache:
            solid=step_shape(ctx["parts"][pid],ctx["root"])
            require(len(solid.solids())==1,"one solid per probed instance")
            cache[pid]=(solid,BRepClass3d_SolidClassifier(solid.solids()[0].wrapped))
        model,test=cache[pid]
        test.Perform(gp_Pnt(*xyz),1e-6)
        return 1 if test.State()==TopAbs_IN else 0 if test.State()==TopAbs_OUT else -1

    for op in case["fits"]:
        if op["model"] not in ("pair","chain"):
            continue
        points=[]
        offset=.008
        try:
            fs=op.get("features",[])
            require(fs and {f["part"] for f in fs}==set(op["parts"]), "probe all mating parts")
            if op["model"]=="pair":
                # A tolerance pass on declared values cannot cover unconstrained
                # probe error. Four signed boundaries contribute to a pair gap.
                if op.get("parameter"):
                    from .fits import interval
                    profile=ctx.get("profile",case.get("machine",{}))
                    window=interval(op,ctx["parts"],profile.get("tolerances",{}),{},ctx.get("gauging"))
                    slack=window["low"]-window["min_allowed_mm"]
                    if window["max_allowed_mm"] is not None:
                        slack=min(slack,window["max_allowed_mm"]-window["high"])
                    if slack>=0:
                        offset=min(.0001,slack/8)
                        require(offset>=.000005,"配合余量不足以分辨实体与声明尺寸，请单独核验功能面。")
                require([f["part"] for f in fs]==op["parts"] and
                        [f["mm"] for f in fs]==op["values_mm"] and
                        [f["hole"] for f in fs]==[True,False],"hole / shaft mismatch")
            for f in fs:
                part,center=f["part"],f["center"]
                axis=f.get("span",f["axis"])
                require(vec(center) and axis in ("X","Y","Z"), "point or axis")
                j="XYZ".index(axis)
                if "mm" in f:
                    require(number(f["mm"]) and f["mm"]>0 and type(f["hole"]) is bool,"diameter or role")
                else:
                    require(f["inside"] in (-1,1),"face normal")
                for side in ((-1,1) if "mm" in f else (1,)):
                    q=list(center)
                    q[j]+=side*f.get("mm",0)/2
                    direction=(side if f["hole"] else -side) if "mm" in f else f["inside"]
                    values=[]
                    for sign in (-1,1):
                        xyz=q.copy()
                        xyz[j]+=direction*offset*sign
                        values.append(inside(part,xyz))
                    points.append(dict(part=part,point_mm=q,axis=axis,inside=direction,states=values))
            failed=[p for p in points if p["states"]!=[0,1]]
            state="blocked" if failed else "pass"
            detail=f"截面点 {len(points)} 处，实体边界不符 {len(failed)} 处。"
        except Exception as exc:
            state,detail="unknown",str(exc)[:300]
        yield item("fit",op["id"],state,"fit.section",detail,
                   "核对实例、位置、方向和源尺寸。局部探测不覆盖完整轮廓。",
                   parts=op["parts"],offset_mm=offset,probes=points)
