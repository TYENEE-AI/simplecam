"""Bind joint semantics to assembly instances and solve direction-dependent motion chains."""
import math
from bisect import bisect_right
from graphlib import TopologicalSorter

from .common import item, number, require, key_by_id, digest, STATES
from .geometry import vec, sub
from .joint_features import discover, point, radial, axis, scale, dot, cross, I, ZERO


ROTARY={"revolute","slot_rocker","lever"}
KINDS=ROTARY|{"prismatic","orbit","fixed"}


class Infeasible(ValueError):
    """An explicit model contradicts itself or reaches a forbidden configuration."""


def feasible(cond,msg):
    if not cond:
        raise Infeasible(msg)


def translate(t):
    return [[*row[:3],q]for row,q in zip(I,t)]+[I[3][:]]


def rotate(o,u,a):
    c,s=math.cos(a),math.sin(a)
    # Rodrigues' rotation in assembly coordinates.
    m=[]
    for i in range(3):
        row=[c*float(i==j)+(1-c)*u[i]*u[j]+s*cross(u,I[j][:3])[i] for j in range(3)]
        m.append(row+[o[i]-dot(row,o)])
    return m+[I[3][:]]


def compose(a,b):
    return [[dot(row,col)for col in zip(*b)] for row in a]


def port_name(ref):
    return ref if isinstance(ref,str) else ref["part"]+"::"+ref["id"]


def line_agrees(a,o,b,p,tol):
    return abs(dot(a,b))>1-1.e-7 and radial(o,p,b)<=tol


def resolve(row,ports,candidates,parts,tol):
    """Use unique, evidenced constraints. Preserve supplied axis orientation, including signs."""
    j=row.copy()
    ids=j["parts"]
    require(isinstance(ids,list) and ids and len(ids)==len(set(ids)) and set(ids)<=parts.keys(),"motion parts")
    kind=j.get("type","auto")
    names=[port_name(p)for p in j.get("ports",[])]
    if "port" in j:
        names.append(port_name(j["port"]))
    require(len(set(names))==len(names) and set(names)<=ports.keys(),"unknown or duplicate port")
    require(all(ports[k]["part"] not in ids for k in names),"housing cannot rotate with its own output")
    sources=[]
    refs=[x for x in candidates if set(x["parts"])&set(ids) and
          (not j.get("fit") or j["fit"]==x.get("fit"))]
    # A fit alone is selectable only with an explicit member and a single independent axis.
    selected=None
    if j.get("fit") or (not names and kind not in ("fixed","orbit") and (kind=="auto" or "axis" not in j)):
        options=[x for x in refs if kind in ("auto",x["type"]) or
                 (kind in ROTARY and x["type"]=="revolute")]
        if j.get("fit"):
            require(options,"missing or incompatible fit reference")
        require(len(options)>0, "no joint evidence")
        selected=options[0]
        require(all(x["type"]==selected["type"] and abs(dot(x["axis"],selected["axis"]))>1-1.e-7
                    and (x["type"]=="prismatic" or line_agrees(x["axis"],x["origin_mm"],
                         selected["axis"],selected["origin_mm"],tol)) for x in options),
                "ambiguous candidate axes, specify a fit or pose")
        j["candidate_sources"]=sorted({x["source"] for x in options})
        sources.extend(j["candidate_sources"])
        if kind=="auto":
            kind=selected["type"]
        if not names:
            keys={x["port"] for x in options if x.get("port") and x.get("driven") in ids}
            require(len(keys)<=1,"ambiguous drive")
            names.extend(sorted(keys))
    if not names and kind in ROTARY and not j.get("unpowered"):
        # Only auto-bind a selected active part to a unique matched output line.
        keys={x["port"]for x in refs if x.get("port") and x.get("driven") in ids
              and ("axis" not in j or abs(dot(axis(j["axis"]),x["axis"]))>1-1.e-7)
              and ("origin_mm" not in j or radial(j["origin_mm"],x["origin_mm"],x["axis"])<=tol)}
        require(len(keys)<=1,"ambiguous output, select port(s)")
        names.extend(sorted(keys))
    if names:
        sources.append("interface")
        if kind=="auto":
            kind=ports[names[0]]["kind"]
    require(kind in KINDS,"unsupported kinematic relationship")
    if names:
        require(all(ports[k]["part"] not in ids for k in names),"housing is also moving output")
    first=ports[names[0]] if names else selected or {}
    if kind in ("fixed","orbit"):
        require(not names,"fixed/orbit cannot bind directly to a port")
        u,o=None,ZERO
    else:
        u=axis(j.get("axis",first.get("axis")))
        o=j.get("origin_mm",first.get("origin_mm",ZERO if kind=="prismatic" else None))
        require(vec(o),"missing pivot origin_mm")
        for p in [ports[k]for k in names]+([selected] if selected else []):
            rotary=p.get("kind",p["type"])=="revolute"
            feasible(rotary==(kind in ROTARY) and abs(dot(p["axis"],u))>1-1.e-7
                     and (not rotary or radial(o,p["origin_mm"],u)<=tol),"axis disagrees with interface")
    if "axis" in row or not sources:
        sources.append("declared")
    j.update(type=kind,ports=names,axis=u,origin_mm=list(o),unit="deg" if kind in ROTARY else "mm",
             source="+".join(dict.fromkeys(sources)),parent=j.get("parent"),driver=j.get("driver"))
    return j


def compile_chain(motion,ports,candidates,parts,tol):
    rows=key_by_id(motion["joints"])
    require(rows,"no joint relationships")
    graph=TopologicalSorter()
    assigned={}
    used=set()
    for key,row in rows.items():
        deps={row[k] for k in ("driver","parent") if row.get(k)}
        require(deps<=rows.keys(),"unknown parent or driver")
        graph.add(key,*sorted(deps))
    chain={}
    for key in graph.static_order():
        j=resolve(rows[key],ports,candidates,parts,tol)
        j["motion"]=motion["id"]
        for ident in j["parts"]:
            require(ident not in assigned and ident not in ports,"instance assigned to multiple joints or port key")
            assigned[ident]=key
        require(not used.intersection(j["ports"]),"output assigned twice")
        used.update(j["ports"])
        kind,driver=j["type"],j["driver"]
        if kind=="fixed":
            require(not driver,"fixed uses parent only")
        if kind in ("lever","slot_rocker","orbit") or "pin_mm" in j:
            require(driver and not j["parent"],"pin/lever relation needs one driver in assembly frame")
        if kind=="lever":
            r=j.get("radius_mm")
            require(chain[driver]["type"]=="prismatic" and number(r) and r>0 and number(j.get("offset_mm",0)),
                    "lever radius, offset or prismatic reference")
        if kind in ("slot_rocker","orbit") or "pin_mm" in j:
            require(kind in ("slot_rocker","orbit","prismatic") and vec(j.get("pin_mm")), "pin_mm")
        if "table" in j:
            require(not driver and kind in ("revolute","prismatic") and "ratio" not in j,
                    "table must directly map input to rotation or translation")
            table=j["table"]
            require(isinstance(table,list) and len(table)>=2 and
                    all(len(t)==2 and all(map(number,t))for t in table)
                    and all(a[0]<b[0]for a,b in zip(table,table[1:])),"monotone table input")
            lo,hi=motion["range"]
            require(table[0][0]<=min(lo,0) and table[-1][0]>=max(hi,0)
                    and abs(interpolate(table,0))<1e-9,"table must cover stroke and preserve zero")
        elif kind in ("revolute","prismatic") and "pin_mm" not in j:
            input_unit=chain[driver]["unit"] if driver else motion.get("unit","deg")
            require(input_unit==j["unit"] or "ratio" in j,"conversion ratio missing")
            require(number(j.get("ratio",1)) and j.get("ratio",1)!=0,"invalid ratio")
        else:
            require("ratio" not in j,"ratio unsupported for this relationship")
        if "limits" in j:
            limits=j["limits"]
            require(len(limits)==2 and all(map(number,limits)) and limits[0]<=limits[1],"limits")
        j["active"]=kind!="fixed" or bool(j["parent"] and chain[j["parent"]]["active"])
        chain[key]=j
    for j in chain.values():
        for token in j["ports"]:
            host=assigned.get(ports[token]["part"])
            require(host is None or host==j["parent"] or chain[host]["type"]=="fixed"
                    and not chain[host]["parent"],"output on moving housing needs its parent")
    return chain


def interpolate(pairs,q):
    k=max(0,min(len(pairs)-2,bisect_right([t[0]for t in pairs],q)-1))
    (x,y),(u,v)=pairs[k:k+2]
    return y+(v-y)*(q-x)/(u-x)


def evaluate_joint(j,q,poses,values):
    kind,u,o=j["type"],j["axis"],j["origin_mm"]
    driver=j["driver"]
    if kind=="fixed":
        return 0.,I
    x=values[driver] if driver else q
    if "pin_mm" in j:
        p=j["pin_mm"]
        r=point(poses[driver],p)
        if kind=="orbit":
            return math.dist(p,r),translate(sub(r,p))
        if kind=="slot_rocker":
            a,b=sub(p,o),sub(r,o)
            feasible(min(radial(p,o,u),radial(r,o,u))>1.e-9,"pin passes through rocker pivot")
            theta=math.atan2(dot(u,cross(a,b)),dot(cross(u,a),cross(u,b)))
            return math.degrees(theta),rotate(o,u,theta)
        value=dot(sub(r,p),u)
    elif kind=="lever":
        radius,offset=j["radius_mm"],j.get("offset_mm",0)
        feasible(max(abs(offset),abs(offset+x))<=radius+1.e-10,"lever travel exceeds radius")
        def phase(d):
            return math.asin(min(1.,max(-1.,d/radius)))
        theta=phase(offset+x)-phase(offset)
        return math.degrees(theta),rotate(o,u,theta)
    elif "table" in j:
        value=interpolate(j["table"],q)
    else:
        value=x*j.get("ratio",1.)
    return value,rotate(o,u,math.radians(value)) if kind in ROTARY else translate(scale(u,value))


def pose(chain,q,previous=None):
    values,poses,transforms,output={},{},{},{}
    for key,j in chain.items():
        value,delta=evaluate_joint(j,q,poses,values)
        if previous is not None and j["type"]=="slot_rocker":
            # Preserve continuous phase across atan2's branch for ratio followers.
            value+=360*round((previous["values"][key]-value)/360)
        require(number(value) and all(number(v)for row in delta for v in row),"non-finite motion")
        if j.get("limits"):
            lo,hi=j["limits"]
            feasible(lo-1.e-9<=value<=hi+1.e-9,f"{key} outside joint limits at {q}")
        if j["parent"]:
            delta=compose(poses[j["parent"]],delta)
        poses[key]=delta
        values[key]=value
        if j["active"]:
            for ident in j["parts"]:
                transforms[ident]=delta
        for port in j["ports"]:
            output[port]=delta
    return dict(q=q,values=values,transforms=transforms,port_transforms=output),poses


def displacement(bound,p):
    if bound is None:
        return None
    o=bound["origin_mm"]
    r=radial(p,o,bound["axis"])if bound.get("axis") else math.dist(p,o)
    return bound["translation_mm"]+bound["angle_rad"]*r


def local_variation(j,values,poses,previous):
    """Upper bound on total variation of this scalar joint coordinate (deg or mm)."""
    kind,d=j["type"],j["driver"]
    if kind=="fixed":
        return 0.
    if "table" in j or (d is None and kind in ("revolute","prismatic")):
        # The grid always contains every tabulated knot.
        return abs(values[0][j["id"]]-values[1][j["id"]])
    driver_bound,variation=previous[d]
    if "pin_mm" in j:
        p=j["pin_mm"]
        length=displacement(driver_bound,p)
        if kind!="slot_rocker" or length is None:
            return length
        # |theta'| <= |v_pin| / radius, with a lower bound on projected radius.
        radii=[radial(point(t[d],p),j["origin_mm"],j["axis"])for t in poses]
        gap=(sum(radii)-length)/2
        if gap<=1e-9:
            return None
        upper=math.degrees(length/gap)
        # Coarse samples cannot identify the turn count of an unwrapped angle.
        return upper if upper<180 else None
    if variation is None:
        return None
    if kind=="lever":
        peak=(sum(abs(v[d]+j.get("offset_mm",0))for v in values)+variation)/2
        r=j["radius_mm"]
        if peak>=r-1e-9:
            return None
        return math.degrees(variation/math.sqrt(r*r-peak*peak))
    return abs(j.get("ratio",1))*variation


def interval_bounds(chain,prev,current):
    """Total path length <= U + A*r, including serial carriers and hidden reversals.

    If f has variation L on [a,b], |f(t)| <= (|f(a)| + |f(b)| + L)/2
    by splitting the path at t. This holds even for non-monotone sliders.
    """
    a,ta=prev
    b,tb=current
    state,records={},{}
    for key,j in chain.items():
        variation=local_variation(j,[a["values"],b["values"]],[ta,tb],state)
        o=j["origin_mm"]
        if variation is None:
            bound=None
        else:
            bound=dict(origin_mm=o,translation_mm=0.,angle_rad=0.)
            if j["type"] in ROTARY:
                bound.update(angle_rad=math.radians(variation),axis=j["axis"])
            else:
                bound.update(translation_mm=variation)
        if j["parent"]:
            parent=state[j["parent"]][0]
            if parent is None or bound is None:
                bound=None
            elif j["type"]=="fixed":
                bound=parent
            else:
                # Add parent's variation at child's local pivot and cover the initial radius.
                # For sliders the pivot itself can be translated before parent rotation.
                shift=((abs(a["values"][key])+abs(b["values"][key])+variation)/2
                       if j["type"]=="prismatic" else 0.)
                bound=dict(origin_mm=o,
                    translation_mm=bound["translation_mm"]+displacement(parent,o)+parent["angle_rad"]*shift,
                    angle_rad=bound["angle_rad"]+parent["angle_rad"])
        state[key]=bound,variation
        if j["active"]:
            for pid in j["parts"]+j["ports"]:
                records[pid]=bound
    return records


def solve(motion,ports,candidates,parts,tol):
    lo,hi=motion["range"]
    n=motion.get("samples",73)
    unit=motion.get("unit","deg")
    require(unit in ("mm","deg") and number(lo) and number(hi) and lo<hi,"input range or unit")
    require(type(n) is int and 2<=n<=100001,"samples must be 2 to 100001")
    chain=compile_chain(motion,ports,candidates,parts,tol)
    grid={lo,hi}
    grid.update(lo+(hi-lo)*(i/(n-1))for i in range(1,n-1))
    for q in motion.get("extra",[]):
        require(number(q) and lo<=q<=hi,"extra position outside stroke")
        grid.add(q)
    for j in chain.values():
        grid.update(x for x,y in j.get("table",[]) if lo<x<hi)
    require(len(grid)<=100001,"too many motion samples")
    frames,bounds=[],[]
    previous=None
    for q in sorted(grid):
        current=pose(chain,q,previous[0] if previous else None)
        if previous is not None:
            bounds.append(interval_bounds(chain,previous,current))
        frames.append(current[0])
        previous=current
    moving=sorted({pid for j in chain.values() if j["active"] for pid in j["parts"]})
    require(moving,"no movable instances")
    require(any(any(abs(x-y)>1.e-10 for r,s in zip(t,I)for x,y in zip(r,s))for f in frames
                for t in f["transforms"].values()),"all sampled poses coincide with zero, refine grid")
    return dict(id=motion["id"],unit=unit,range=[lo,hi],samples=len(frames),parts=moving,
                frames=frames,segment_bounds=bounds,bound_method="total_variation",
                relationships_sha256=digest(motion)),list(chain.values())


def classify(relations,candidates,ports,moving):
    """A driven pin is not a stationary guide, even if the zero fits look identical."""
    roles={}
    def mark(key,label):
        roles.setdefault(key,set()).add(label)
    for j in relations:
        for p in j["parts"]:
            mark(p,"rigid_follower" if j["type"]=="fixed" and j["active"] else j["type"])
        for key in j["ports"]:
            mark(ports[key]["part"],"housing")
            mark(key,"rotating_shaft" if ports[key]["kind"]=="revolute" else "moving_output")
    for c in candidates:
        if c["type"]=="prismatic" and c.get("slider") in moving:
            mark(c["slider"],"slotted_member")
            mark(c["pin"],"moving_pin" if c["pin"] in moving else "fixed_guide")
        elif c.get("bore") in moving and c["type"]=="revolute":
            mark(c["bore"],"bearing")
            mark(c["pin"],"moving_pin" if c["pin"] in moving else "fixed_pivot")
    return {key:sorted(v)for key,v in roles.items()}


def analyze(case,ctx):
    """Return typed evidence and world-left transforms. No inferred control commands."""
    rows,joints,motions,ports,candidates=[],[],[],[],[]
    active=set()
    roles={}
    try:
        cfg=case.get("codesign",{}).get("kinematics",{})
        require(isinstance(cfg,dict),"kinematics must be an object")
        parts=ctx["parts"]
        ports,candidates=discover(case,ctx,cfg,rows)
        ids={v["key"]:v for v in ports}
        require(len(ids)==len(ports),"duplicate port")
        for p in ports:
            roles.setdefault(p["part"],set()).add("housing")
        for c in candidates:
            if c.get("pin"):
                roles.setdefault(c["pin"],set()).add("pin_candidate")
            if c.get("slider"):
                roles.setdefault(c["slider"],set()).add("slider_candidate")
        specs=key_by_id(cfg.get("motions",[]))
        for key,m in specs.items():
            targets=[]
            try:
                targets=sorted({p for j in m["joints"]for p in j["parts"] if p in parts})
                result,relations=solve(m,ids,candidates,parts,cfg.get("axis_tolerance_mm",.02))
                result["roles"]=classify(relations,candidates,ids,set(result["parts"]))
                motions.append(result)
                joints.extend(relations)
                active.update(result["parts"])
                for j in relations:
                    for p in j["parts"]:
                        roles.setdefault(p,set()).add(j["type"])
                    for p in j["ports"]:
                        roles.setdefault(p,set()).add("rotating_shaft" if ids[p]["kind"]=="revolute" else "moving_output")
                missing=sum(1 for r in result["segment_bounds"]if any(v is None for v in r.values()))
                is_candidate=any("step." in j["source"] and "fit." not in j["source"] and
                                 "interface" not in j["source"] for j in relations)
                rows.append(item("operate",key,"unknown" if missing or is_candidate else "pass","joint.motion",
                                 f'{len(relations)} 个运动关系，{result["samples"]} 个位置，{missing} 段缺少连续位移上界。',
                                 "复核实际运动副、传动与行程。几何候选需要补充运动约束，区间界不足时应加密采样。",
                                 parts=targets,geometry_only=is_candidate))
            except (ValueError,KeyError,TypeError,IndexError,AttributeError,ArithmeticError) as exc:
                rows.append(item("operate",key,"blocked" if isinstance(exc,Infeasible) else "unknown",
                                 "joint.invalid",str(exc)[:250],
                                 "补齐可核实的运动连接，核对轴心、输入范围、方向和传动关系。",parts=targets))
        required=set(cfg.get("required_parts",[]))
        require(required<=parts.keys(),"required joint instance missing")
        if not specs or required-active:
            rows.append(item("operate","@joints","unknown","joint.coverage",
                             "尚未明确运动任务或未覆盖必动件。","指定驱动坐标、受控件及从动关系。",
                             parts=sorted(required-active)))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,ArithmeticError) as exc:
        rows.append(item("operate","@joints","unknown","joint.input",str(exc)[:250],
                         "补齐接口和总装坐标后再计算运动。",parts=[]))
    return dict(status=max((r["status"]for r in rows),key=STATES.index,default="unknown"),
                findings=rows,ports=ports,candidates=candidates,
                roles={k:sorted(v)for k,v in roles.items()},joints=joints,motions=motions)
