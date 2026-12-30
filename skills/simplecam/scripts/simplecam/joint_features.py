"""Evidence for possible joints. A coaxial pair alone cannot prove its allowed motion."""
import math
from itertools import combinations
from pathlib import Path

from .common import item, key_by_id, number, read, require, sha
from .geometry import step_shape, sub, vec


ZERO = [0., 0., 0.]
I = [[1.,0.,0.,0.],[0.,1.,0.,0.],[0.,0.,1.,0.],[0.,0.,0.,1.]]


def scale(a, s):
    return [v*s for v in a]


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def cross(a,b):
    return [a[i-2]*b[i-1]-a[i-1]*b[i-2] for i in range(3)]


def axis(v):
    if isinstance(v,str):
        require(v in ("X","Y","Z"), "axis must be X/Y/Z or a three-vector")
        v=I["XYZ".index(v)][:3]
    require(vec(v) and math.hypot(*v)>1e-10, "axis is missing or zero")
    return scale(v,1/math.hypot(*v))


def radial(p,o,u):
    return math.hypot(*cross(sub(p,o),u))


def point(m,v,w=1):
    return [dot(r,v)+w*r[3] for r in m[:3]]


def placement(p):
    m=p.get("matrix_mm")
    require(isinstance(m,list) and len(m)==4 and m[3]==[0,0,0,1]
            and all(len(r)==4 and all(map(number,r)) for r in m), "missing rigid placement")
    a,b,c=(r[:3] for r in m[:3])
    require(all(abs(dot(v,v)-1)<2e-8 for v in (a,b,c)) and
            abs(dot(a,b))<1e-8 and math.dist(cross(a,b),c)<3e-8, "not a right-handed rigid placement")
    return m


def ports_for(pid,p,ref,root):
    """Transform, never invent, local interface metadata. Require binding to actual part."""
    if isinstance(ref,str):
        ref={"file":ref}
    f=(root/ref["file"]).resolve()
    fingerprint=sha(f)
    require(ref.get("sha256",fingerprint)==fingerprint, "interface file changed")
    doc=read(f)
    model_hash=doc.get("sha256",{})
    model_hash=model_hash.get("step") if isinstance(model_hash,dict) else model_hash
    require(model_hash and model_hash==p.get("sha256"),"interface STEP hash mismatch")
    if p.get("file"):
        require(sha(root/p["file"])==model_hash,"stale part file")
    require(doc.get("units","mm")=="mm","interface must use mm")
    if p.get("sku") and doc.get("id"):
        require(p["sku"]==doc["id"],"interface definition mismatch")
    m=placement(p)
    out=[]
    for ident,v in key_by_id(doc["interfaces"]).items():
        kind=v.get("joint")
        if not kind:
            kind={"rotary_output":"revolute","double_flat_output":"revolute",
                  "linear_output":"prismatic"}.get(v.get("type"))
        if kind not in ("revolute","prismatic"):
            continue
        require(vec(v.get("point_mm")),f"{ident} point_mm")
        require("::" not in pid and "::" not in ident,"ambiguous joint id")
        x=dict(part=pid,id=ident,key=pid+"::"+ident,kind=kind,type=v.get("type"),
               origin_mm=point(m,v["point_mm"]),axis=axis(point(m,axis(v["axis"]),0)),
               source_sha256=model_hash,interface_sha256=fingerprint,
               role="moving_output",host_role="housing")
        for field in ("projection_mm","diameter_mm","collar_projection_mm","collar_diameter_mm",
                      "across_flats_mm","bore_mm","travel_deg","rated_torque_Nm","torque_Nm"):
            val=v.get(field)
            if val is not None and field.endswith("_mm"):
                require(number(val) and val>=0, "invalid interface dimension")
            x[field]=val
        if v.get("flat_normal") is not None:
            x["flat_normal"]=axis(point(m,axis(v["flat_normal"]),0))
        out.append(x)
    return out


def fit_candidates(ops,parts,ports,tol):
    """Match probed centres and roles. Distinguish pin axis from slot travel."""
    out=[]
    for op in ops:
        kind=op.get("kind")
        if op.get("model")!="pair" or kind not in ("rotate","slide","locate","clamp","spline","keyway"):
            continue
        f=op.get("features",[])
        if len(f)!=2 or not all(vec(i.get("center")) and i.get("axis") for i in f):
            continue
        holes=[i for i in f if i.get("hole") is True]
        pins=[i for i in f if i.get("hole") is False]
        if not (len(holes)==len(pins)==1):
            continue
        hole,pin=holes[0],pins[0]
        a,b=hole["part"],pin["part"]
        require(a!=b and {a,b}==set(op["parts"]) and a in parts and b in parts,"fit membership mismatch")
        if op.get("source_hashes"):
            require(all(op["source_hashes"].get(i)==parts[i].get("sha256") for i in [a,b]),"stale fit evidence")
        u=axis(pin["axis"])
        if abs(dot(u,axis(hole["axis"])))<1-1e-7:
            continue
        x,y=hole["center"],pin["center"]
        if kind=="slide":
            if not hole.get("span"):
                continue
            span=axis(hole["span"])
            if abs(dot(span,u))>1e-6 or abs(dot(span,sub(x,y)))>tol:
                continue
            out.append(dict(type="prismatic",source="fit.slot",fit=op["id"],parts=[a,b],
                            slider=a,pin=b,axis=axis(cross(u,span)),pin_axis=u,origin_mm=y,
                            confidence="constraint_only"))
            continue
        if radial(x,y,u)>tol:
            continue
        if kind=="rotate":
            out.append(dict(type="revolute",source="fit.bearing",fit=op["id"],parts=[a,b],
                            bore=a,pin=b,axis=u,origin_mm=y,confidence="constraint_only"))
        for port in ports:
            if port["part"]!=b or port["kind"]!="revolute":
                continue
            length=port.get("projection_mm")
            if not length:
                continue
            o,t=port["origin_mm"],port["axis"]
            if abs(dot(u,t))>1-1e-7 and radial(y,o,t)<=tol and -length-tol<=dot(sub(y,o),t)<=tol:
                out.append(dict(type="revolute",source="fit.output",fit=op["id"],parts=[a,b],
                                driven=a,housing=b,port=port["key"],axis=t,origin_mm=o,
                                confidence="interface_plus_fit"))
    return out


def primitives(pid,shape):
    """Collapse cylindrical seam splits. Require opposed planar sides for a rounded slot."""
    import build123d as bd
    from OCP.BRepTools import BRepTools
    arcs,planes={},[]
    for f in shape.faces():
        if f.geom_type==bd.GeomType.PLANE:
            planes.append((list(f.normal_at()),[list(v) for v in f.vertices()]))
            continue
        if f.geom_type!=bd.GeomType.CYLINDER:
            continue
        u=axis(list(f.axis_of_rotation.direction))
        if u[max(range(3),key=lambda n:abs(u[n]))]<0:
            u=scale(u,-1)
        o=list(f.axis_of_rotation.position)
        pts=[list(v)for v in f.vertices()]
        if not pts:
            continue
        low,high=min(dot(u,v)for v in pts),max(dot(u,v)for v in pts)
        if high-low<1e-6:
            continue
        center=list(sub(o,scale(u,dot(u,o)-(low+high)/2)))
        delta=sub(list(f.position_at(.5,.5)),center)
        role="bore" if dot(delta,list(f.normal_at(.5,.5)))<0 else "pin"
        token=(role,*[round(x,6)for x in (*u,*center,low,high,f.radius)])
        row=arcs.setdefault(token,dict(part=pid,role=role,axis=u,origin_mm=center,r=f.radius,
                                       half=(high-low)/2,angle=0.))
        u0,u1,_,_=BRepTools.UVBounds_s(f.wrapped)
        row["angle"]+=abs(u1-u0)
    circles=[v for v in arcs.values() if abs(v["angle"]-math.tau)<1.e-4]
    halves=[v for v in arcs.values() if v["role"]=="bore" and abs(v["angle"]-math.pi)<1.e-4]
    for a,b in combinations(halves,2):
        u=a["axis"]
        x,y=a["origin_mm"],b["origin_mm"]
        d=sub(y,x)
        if (abs(dot(u,b["axis"]))<1-1.e-7 or abs(a["r"]-b["r"])>1.e-5
                or abs(dot(d,u))>1.e-5 or math.hypot(*d)<1.e-5 or abs(a["half"]-b["half"])>1.e-5):
            continue
        v=axis(d)
        n=cross(u,v)
        # Each wall must have both cap endpoints and point into the slot.
        signs=set()
        for normal,points in planes:
            if abs(dot(n,normal))<1-1.e-7:
                continue
            if all(any(radial(q,list(sub(c,scale(normal,a["r"]))),u)<1.e-5
                       and abs(abs(dot(u,sub(q,c)))-a["half"])<1.e-5 for q in points)for c in (x,y)):
                signs.add(1 if dot(n,normal)>0 else -1)
        if len(signs)==2:
            circles.append(dict(a,role="slot",slide_axis=v,travel_mm=math.hypot(*d),end_mm=y))
    return circles


def geometry_candidates(features,gap,tol):
    out=[]
    for hole in features:
        if hole["role"]=="pin":
            continue
        a,u,o=hole["part"],hole["axis"],hole["origin_mm"]
        for pin in features:
            if pin["role"]!="pin" or pin["part"]==a or abs(dot(pin["axis"],u))<1-1e-7:
                continue
            clearance=2*(hole["r"]-pin["r"])
            if not -1e-6<=clearance<=gap:
                continue
            p=pin["origin_mm"]
            depth=min(2*hole["half"],2*pin["half"],hole["half"]+pin["half"]-abs(dot(sub(p,o),u)))
            if depth<=1e-5:
                continue
            slide=hole["role"]=="slot"
            q=p
            if slide:
                v=hole["slide_axis"]
                t=dot(sub(p,o),v)
                if t < -tol or t > hole["travel_mm"]+tol:
                    continue
                q=sub(p,scale(v,t))
            if radial(q,o,u)>tol:
                continue
            obj=dict(type="prismatic" if slide else "revolute",source="step.slot" if slide else "step.cylinders",
                     confidence="geometry_only",parts=[a,pin["part"]],pin=pin["part"],bore=a,
                     axis=v if slide else u,origin_mm=p,overlap_mm=depth,diametral_gap_mm=clearance)
            if slide:
                obj.update(slider=a,pin_axis=u,travel_mm=hole["travel_mm"],zero_along_slot_mm=t)
            out.append(obj)
    return out


def discover(case,ctx,cfg,findings):
    parts=ctx["parts"]
    root=Path(ctx["root"])
    tol=cfg.get("axis_tolerance_mm",.02)
    gap=cfg.get("max_diametral_gap_mm",1.)
    require(number(tol) and tol>=0 and number(gap) and gap>=0,"invalid joint match tolerance")
    refs=cfg.get("interfaces",{})
    require(isinstance(refs,dict) and set(refs)<=parts.keys(),"unknown interface host")
    ports=[]
    for pid,p in parts.items():
        ref=refs.get(pid,p.get("interface"))
        if ref is None and p.get("file") and p.get("stock"):
            adj=(root/p["file"]).with_name("interface.json")
            if adj.is_file():
                ref=str(adj)
        if ref is not None:
            try:
                ports.extend(ports_for(pid,p,ref,root))
            except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
                findings.append(item("operate",pid,"unknown","joint.interface",str(exc),
                                     "核对接口文件、实例坐标和 STEP 版本。",parts=[pid]))
    candidates=fit_candidates(case.get("fits",[]),parts,ports,tol)
    request=cfg.get("geometry",not case.get("fits"))
    if request:
        ids=list(parts) if request is True else request
        require(isinstance(ids,list) and len(set(ids))==len(ids) and set(ids)<=parts.keys(),"geometry instances")
        features=[]
        for pid in ids:
            if not parts[pid].get("file") and request is True:
                continue
            try:
                features.extend(primitives(pid,step_shape(parts[pid],root)))
            except Exception as exc:
                findings.append(item("operate",pid,"unknown","joint.geometry",str(exc)[:200],
                                     "用闭合 STEP 核验圆柱面或给出配合特征。",parts=[pid]))
        candidates.extend(geometry_candidates(features,gap,tol))
    return ports,candidates
