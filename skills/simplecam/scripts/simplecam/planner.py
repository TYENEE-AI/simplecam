"""Bounded translational assembly planning in final assembly coordinates."""
from collections import Counter
from copy import deepcopy
from graphlib import TopologicalSorter, CycleError
from itertools import combinations
from pathlib import Path
import math
import time

from .assembly import sequence, verify_report
from .common import digest, number, require, item, sha
from .geometry import ZERO, axial, overlap, step_shape, sub, vec, volume

SIDES=("+Z","-Z","+Y","-Y","+X","-X")
UNIT={s:tuple((1 if s[0]=="+" else -1)*int(s[1]==c) for c in "XYZ") for s in SIDES}


def ballpark(box):
    return math.prod(b-a for a,b in zip(*box))


def translate(p,direction,amount):
    return tuple(x+d*amount for x,d in zip(p,UNIT[direction]))


def last(path):
    for v in reversed(path[:-1]):
        n=math.hypot(*v)
        if n:
            return next((s for s,u in UNIT.items() if math.dist(tuple(x/n for x in v),u)<1e-9),None)


def path_valid(paths,ids):
    return (isinstance(paths,dict) and set(paths)==set(ids) and
            len({len(v) for v in paths.values()})==1 and
            all(len(v)>=2 and all(map(vec,v)) and any(v[0]) and tuple(v[-1])==ZERO
                for v in paths.values()))


def partition(rows,ids):
    require(rows and all(isinstance(r["ids"],list) and r["ids"] for r in rows)
            and Counter(i for r in rows for i in r["ids"])==Counter(list(ids)),
            "分组须恰好覆盖每个实例一次。")
    return {i:n for n,r in enumerate(rows) for i in r["ids"]}


class Limit(Exception):
    pass


class Conflict(Exception):
    def __init__(self,reason,parts=()):
        self.parts=list(parts)
        super().__init__(reason)


class Geometry:
    """Local caches. Treat overlapping unclassified bounding boxes as unknown."""
    def __init__(self,parts,root,tick):
        self.parts,self.root,self.tick=parts,root,tick
        self.boxes,self.shapes,self.memo={},{},{}

    def box(self,i):
        if i not in self.boxes:
            row=self.parts[i]
            if row.get("file"):
                self.tick()
                shape=step_shape(row,self.root)
                self.shapes[i]=shape
                bb=shape.bounding_box()
                box=[list(bb.min),list(bb.max)]
            else:
                box=row.get("aabb_mm")
            require(box and len(box)==2 and all(map(vec,box))
                    and all(a<b for a,b in zip(*box)), "缺少有效几何或装配包络 "+i)
            self.boxes[i]=box
        return self.boxes[i]

    def solid(self,i):
        if i not in self.shapes:
            import build123d as bd
            box=self.box(i)
            self.shapes[i]=bd.Solid.make_box(*sub(box[1],box[0]),plane=bd.Plane(origin=tuple(box[0])))
        return self.shapes[i]

    def exact(self,a,b,x,y,window):
        import build123d as bd
        speed=math.dist(x,y)
        # Reuse axial prisms where possible; bound the cost of unresolved contacts.
        if speed:
            for args in ((a,b,x,y),(b,a,sub(ZERO,x),sub(ZERO,y))):
                self.tick()
                try:
                    result=axial(*args)
                except Exception:
                    result=None
                if result:
                    return result
        pending=[window]
        for _ in range(32):
            if not pending:
                return "pass",None
            self.tick("checks")
            lo,hi=pending.pop()
            mid=(lo+hi)/2
            offset=tuple(w+mid*(v-w) for w,v in zip(x,y))
            shifted=a.moved(bd.Location(offset))
            hit=volume(shifted,b)
            if hit>1e-8:
                return "blocked",dict(t=mid,common_mm3=hit)
            if not speed:
                return "pass",None
            gap=max(0.,shifted.distance_to(b)-1e-6)
            if gap>speed*(hi-lo)/2:
                continue
            if speed*(hi-lo)<=1e-5:
                break
            radius=gap/speed
            pending.extend([(lo,mid-radius),(mid+radius,hi)])
        return "unknown",dict(reason="unresolved_contact")

    def edge(self,i,j,x,y):
        key=(i,j,x,y)
        if key in self.memo:
            return self.memo[key]
        window=overlap(self.box(i),self.box(j),x,y)
        if window is None:
            return None
        self.tick("checks")
        types=[("step" if self.parts[p].get("file") else
                "box" if self.parts[p].get("geometry")=="box" else "envelope") for p in [i,j]]
        if types==["box","box"]:
            state,witness="blocked",dict(t=sum(window)/2)
        elif "envelope" in types:
            state,witness="unknown",dict(reason="envelopes_only")
        else:
            try:
                state,witness=self.exact(self.solid(i),self.solid(j),x,y,window)
            except Limit:
                raise
            except Exception as exc:
                state,witness="unknown",dict(reason="geometry",message=str(exc)[:180])
        result=None if state=="pass" else dict(parts=[i,j],status=state,window=window,
                                              relative_mm=[x,y],witness=witness)
        self.memo[key]=result
        return result

    def check(self,paths,prior,prepared):
        ids=list(paths)
        outside=[[fn(self.box(j)[q][k] for j in prior) for k in range(3)]
                 for q,fn in enumerate((min,max))] if prior else None
        if outside:
            for i in ids:
                p=paths[i][0]
                if overlap(self.box(i),outside,p,p):
                    return dict(parts=[i],segment=0,status="unknown",
                                witness=dict(reason="approach_inside_assembly"))
        pairs=[(i,j) for i in ids for j in prior]
        if not prepared:
            pairs.extend(combinations(ids,2))
        for i,j in pairs:
            row=paths[i]
            other=paths.get(j,[ZERO]*len(row))
            relative=[sub(x,y) for x,y in zip(row,other)]
            for n,(x,y) in enumerate(zip(relative,relative[1:]),1):
                hit=self.edge(i,j,x,y)
                if hit:
                    return dict(hit,segment=n)
        return None


class Planner:
    def __init__(self,case,ctx):
        self.start=time.monotonic()
        self.parts=ctx["parts"]
        self.root=Path(ctx["root"])
        self.a=case.get("assembly",{})
        cfg=case.get("codesign",{}).get("planning",{})
        self.opts={} if cfg is True else cfg
        require(isinstance(self.opts,dict),"planning 对象")
        self.policy=self.opts.get("policy","search")
        require(self.policy in ("search","certified"),"不支持的规划策略。")
        self.limits=dict(states=1200,routes=3500,checks=3200,seconds=120,replans=3)
        for k,v in self.limits.items():
            x=self.opts.get("max_"+k,v)
            require((number(x) if k=="seconds" else type(x) is int) and x>0, "预算须为正值。")
            self.limits[k]=x
        self.stage=self.opts.get("clearance_mm",2.)
        require(number(self.stage) and self.stage>0,"外部起点裕量须为正值。")
        self.detours=self.opts.get("detours",True)
        require(type(self.detours) is bool,"detours 须为布尔值。")
        directions=self.opts.get("directions",list(SIDES))
        allowed=self.opts.get("allowed",{})
        require(isinstance(allowed,dict) and set(allowed)<=self.parts.keys(),"未知方向约束成员。")
        for d in [directions,*allowed.values()]:
            require(isinstance(d,list) and d and set(d)<=UNIT.keys(),"方向为 +/-X、+/-Y、+/-Z。")
        self.allowed={p:list(dict.fromkeys(d for d in directions if d in allowed.get(p,directions)))
                      for p in self.parts}
        self.restrict=set(allowed) if "directions" not in self.opts else set(self.parts)
        self.stats=dict(states=0,routes=0,checks=0,backtracks=0,generated=0,certified=0,
                        detours=0,attempted_replans=0,reordered=False)
        self.hits=[]
        self.warnings=[]
        self.geo=Geometry(self.parts,self.root,self.tick)
        self.proof=None
        self.uncertain=False
        self.active=[]

    def tick(self,field=None):
        if time.monotonic()-self.start>self.limits["seconds"]:
            raise Limit("seconds")
        if field:
            if self.stats[field]>=self.limits[field]:
                raise Limit(field)
            self.stats[field]+=1

    def templates(self):
        declared=self.a.get("moves") or self.opts.get("groups")
        if declared:
            rows=deepcopy(declared)
        else:
            supply=self.a.get("supplied",[])
            used={p for group in supply for p in group}
            bolts={x["bolt"] for x in self.a.get("links",[]) if x.get("bolt")}
            rows=[dict(ids=[p],method="thread" if p in bolts else "rigid")
                  for p in self.parts if p not in used]
            rows.extend(dict(ids=group,method="stock") for group in supply)
        require(isinstance(rows,list),"分组须为列表。")
        lookup=partition(rows,self.parts)
        prior=list(self.a.get("precedes",[]))
        for u,v in self.opts.get("before",[]):
            require(u in lookup and v in lookup,"先后约束含未知实例。")
            a,b=lookup[u],lookup[v]
            if a!=b:
                prior.append([a+1,b+1])
            else:
                local=partition(rows[a].get("prep",[]),rows[a]["ids"])
                rows[a].setdefault("prep_precedes",[]).append([local[u]+1,local[v]+1])
        if self.opts.get("base") is not None:
            k=lookup[self.opts["base"]]
            require(len(rows[k]["ids"])==1 and rows[k].get("method","rigid") in ("base","rigid"),
                    "仅可固定单个刚性基准。")
            rows[k]["method"]="base"
        for i,r in enumerate(rows):
            r.setdefault("method","rigid")
            for op in r.get("prep",[]):
                op.setdefault("method","rigid")
        return rows,prior

    def graph(self,rows,edges):
        ends={i:set() for i in range(len(rows))}
        for u,v in edges:
            require(type(u) is type(v) is int and 1<=u<=len(rows) and 1<=v<=len(rows),
                    "先后关系引用无效步骤。")
            ends[u-1].add(v-1)
        anchors=[i for i,r in enumerate(rows) if r["method"]=="base"]
        if len(anchors)>1:
            raise Conflict("仅允许一个固定基准。")
        for i in anchors:
            require(len(rows[i]["ids"])==1,"基准必须是单件。")
            ends[i].update(set(ends)-{i})
        try:
            tuple(TopologicalSorter(ends).static_order())
        except CycleError as exc:
            raise Conflict("装配优先约束包含环。",[p for i in exc.args[1] for p in rows[i]["ids"]])
        return ends

    def ingest(self,rows):
        proof=self.a.get("evidence")
        require(proof and self.a.get("moves")==rows,"缺少与原动作一致的装配证据。")
        steps=list(sequence(rows,self.parts))
        require(not verify_report(proof,self.parts,rows,steps),"原始装配报告存在未解冲突。")
        bolts=[i for _,_,op,_ in steps if op["method"]=="thread" for i in op["ids"]]
        require(Counter(proof["driver_checks"])==Counter(bolts),"已存批头证据缺失。")
        for step,g in zip(steps,proof["group_checks"]):
            op=step[2]
            require(Counter(g["tool_envelopes"])==Counter(op["ids"] if op["method"]=="thread" else []),
                    "原装配报告的工具范围有变。")
        for pid,row in self.parts.items():
            require(row.get("file") and sha(self.root/row["file"])==row["sha256"]==proof["sha256"][pid],
                    "已存轨迹的几何输入有变。")
        self.proof=proof
        # Rank by a cheap cost proxy, not by component name. Prefer independent
        # main actions over operations internal to a certified subassembly.
        offers=[]
        for _,bench,op,_ in steps:
            group=[self.parts[i] for i in op["ids"]]
            if (op["method"]=="rigid" and not (op.get("loose_offsets_mm") or op.get("loose_offset_mm"))
                    and not any(p["stock"] or p.get("display_only") for p in group)):
                cost=sum(math.prod(p["bounds_mm"]) if vec(p.get("bounds_mm")) else math.inf for p in group)
                offers.append((bench is not None,cost,op))
        count=self.limits["replans"]
        main_count=sum(not b for b,_,_ in offers)
        take=min(2*count,main_count) if main_count>=count else 2*count
        self.shortlist={id(op) for _,_,op in sorted(offers,key=lambda x:x[:2])[:take]}

    def launch(self,ids,prior,d):
        axis="XYZ".index(d[1])
        sign=1 if d[0]=="+" else -1
        side=1 if sign==1 else 0
        far=max((sign*self.geo.box(j)[side][axis] for j in prior),default=0)
        near=min(sign*self.geo.box(i)[1-side][axis] for i in ids)
        return translate(ZERO,d,max(self.stage,far-near+self.stage))

    def bends(self,ids,prior,d,far):
        # Project obstacles to configuration space. Every obstacle face gives a
        # possible turning distance. Midpoints cover channels between faces.
        k="XYZ".index(d[1])
        sign=UNIT[d][k]
        length=abs(far[k])
        bounds={0.,length}
        for i in ids:
            for j in prior:
                for q in (0,1):
                    t=sign*(self.geo.box(j)[q][k]-self.geo.box(i)[1-q][k])
                    if 0<t<length:
                        bounds.add(t)
        edges=sorted(bounds)
        for u,v in zip(edges,edges[1:]):
            turn=translate(ZERO,d,(u+v)/2)
            for lat in SIDES:
                if lat[1]==d[1]:
                    continue
                start=self.launch(ids,prior,lat)
                yield {i:[sub(turn,sub(ZERO,start)),turn,ZERO] for i in ids}

    def permitted(self,op):
        ids=op["ids"]
        w=op.get("waypoints_mm")
        return path_valid(w,ids) and all(i not in self.restrict or last(w[i]) in self.allowed[i] for i in ids)

    def candidates(self,op,prior):
        ids=op["ids"]
        old=op.get("waypoints_mm")
        valid=path_valid(old,ids)
        hints={i:last(old[i]) for i in ids} if valid else {}
        dirs=[s for s in self.allowed[ids[0]] if all(s in self.allowed[i] for i in ids)]
        if valid and all(hints[i] in self.allowed[i] for i in ids):
            if len(set(hints.values()))>1:
                # Opposed simultaneous approaches. A common travel magnitude
                # preserves synchrony and every pair is tested in relative space.
                require(not op.get("prep") and op["method"]!="stock","整体预装组不可异向移动。")
                travel=max(math.hypot(*self.launch([i],prior,hints[i])) for i in ids)
                yield {i:[translate(ZERO,hints[i],travel),ZERO] for i in ids},"generated"
            else:
                h=hints[ids[0]]
                dirs.remove(h)
                dirs.insert(0,h)
        for s in dirs:
            start=self.launch(ids,prior,s)
            yield {i:[start,ZERO] for i in ids},"generated"
        if self.permitted(op) and (not (op.get("prep") or op["method"]=="stock")
                                   or all(w==old[ids[0]] for w in old.values())):
            yield old,"checked_input"
        if self.detours:
            for s in dirs:
                for w in self.bends(ids,prior,s,self.launch(ids,prior,s)):
                    yield w,"detour"

    def remember(self,hit,op,prior):
        if hit["status"]=="unknown":
            self.uncertain=True
        if len(self.hits)>=48:
            return
        targets=[p for p in hit["parts"] if not self.parts[p]["stock"]]
        self.hits.append(dict(hit,moving=op["ids"],installed_count=len(prior),editable=targets,
                              action="尝试先装被挡件、换向或把挡件留至最后封闭。" +
                              ("必要时分件或增加装入口，只改定制件。" if targets else
                               "保留标准件，核实供货、安装基准和预装关系。")))

    def choose(self,op,prior,can_replay):
        ids=op["ids"]
        self.active=ids
        kind=op["method"]
        require(kind in ("stock","snap","thread","rigid","base"),"无效安装方法。")
        if kind=="base" or (not prior and len(ids)==1 and kind=="rigid" and not op.get("prep")
                           and ids[0] not in self.restrict):
            require(not prior and len(ids)==1,"无效基准。")
            row=dict(op,method="base",waypoints_mm={ids[0]:[list(ZERO),list(ZERO)]})
            if "offsets_mm" in row:
                row["offsets_mm"]={ids[0]:list(ZERO)}
            return row,"base"
        if kind=="stock":
            require(all(self.parts[i]["stock"] for i in ids),"库存组包含定制件。")
        prepared=bool(op.get("prep")) or (kind=="stock" and set(ids) in map(set,self.a.get("supplied",[])))
        special=(kind=="snap" or op.get("loose_offsets_mm") or op.get("loose_offset_mm"))
        if special:
            if can_replay:
                return op,"certified"
            self.remember(dict(parts=ids,status="unknown",witness=dict(reason="requires_state_path")),op,prior)
            return None
        replay=can_replay and self.permitted(op)
        if replay:
            budget=(self.stats["generated"]>=self.limits["replans"] or
                    self.stats["attempted_replans"]>=2*self.limits["replans"])
            # Preserve catalogue assemblies with special contact geometry.
            # Spend local replacement budget on independently editable rigid sets.
            if id(op) not in self.shortlist or budget:
                return op,"certified"
            self.stats["attempted_replans"]+=1
        try:
            seen=set()
            for paths,source in self.candidates(op,prior):
                paths={p:[list(v) for v in w] for p,w in paths.items()}
                token=digest(paths)
                if token in seen or replay and paths==op["waypoints_mm"]:
                    continue
                seen.add(token)
                self.tick("routes")
                hit=self.geo.check(paths,prior,prepared)
                if hit:
                    self.remember(hit,op,prior)
                    if replay and len(seen)>=2:
                        break
                    continue
                row=dict(op,waypoints_mm=paths)
                if "offsets_mm" in row:
                    row["offsets_mm"]={i:w[0] for i,w in paths.items()}
                if paths==op.get("waypoints_mm"):
                    source="checked_input"
                return row,source
        except Limit as e:
            if not replay:
                raise
            self.stats["replan_limit"]=str(e)
        if replay:
            return op,"certified"
        return None

    def solve(self,rows,edges,bench=False):
        successors=self.graph(rows,edges)
        original=set(range(len(rows)))
        if self.proof is not None:
            # Preserve the installation context of every imported certificate.
            # Only independently verified replacement paths end in the same state.
            require(all(i<j for i,after in successors.items() for j in after),
                    "原动作违反本次顺序约束，应切换 search 重新规划。")
            results=[]
            prior=[]
            for i,op in enumerate(rows):
                self.stats["states"]+=1
                if self.stats["states"]>self.limits["states"]:
                    raise Limit("states")
                eligible=(op["method"]=="base" or self.permitted(op))
                if self.stats.get("replan_limit") and eligible and op["method"]!="base":
                    found=(op,"certified")
                else:
                    found=self.choose(op,prior,eligible)
                if not found:
                    return None
                chosen,source=found
                if source in ("generated","detour"):
                    self.stats["generated"]+=1
                results.append((i,chosen,source))
                prior.extend(op["ids"])
            return results
        # Reverse assembly is monotone under obstacle removal. Enumerate eligible
        # last groups first; memoize failed subsets to bound permutation search.
        visited=set()
        def dfs(rem):
            if not rem:
                return []
            if rem in visited:
                return None
            visited.add(rem)
            self.tick("states")
            eligible=sorted((i for i in rem if not successors[i]&rem),reverse=True)
            if not bench and not self.a.get("moves") and not self.opts.get("groups"):
                eligible.sort(key=lambda i:sum(ballpark(self.geo.box(k)) for k in rows[i]["ids"]))
            for i in eligible:
                left=rem-{i}
                prior=[p for j in sorted(left) for p in rows[j]["ids"]]
                found=self.choose(rows[i],prior,False)
                if found:
                    solved=dfs(left)
                    if solved is not None:
                        return [*solved,(i,*found)]
                    self.stats["backtracks"]+=1
            return None
        return dfs(frozenset(original))

    def execute(self):
        rows,edges=self.templates()
        self.special_parts={p for row in rows for op in [row,*row.get("prep",[])] for p in op["ids"]
                            if op["method"] in ("thread","stock","snap") or op.get("loose_offset_mm")
                            or op.get("loose_offsets_mm")}
        self.special_parts.update(p for link in self.a.get("links",[]) if link.get("kind")=="thread"
                                  for p in [link.get("bolt"),link.get("nut")] if p)
        if self.policy=="certified":
            self.ingest(rows)
        benches={}
        for i,r in enumerate(rows):
            if r.get("prep"):
                ops=r["prep"]
                partition(ops,r["ids"])
                require(not any(op.get("prep") for op in ops),"仅支持一级预装。")
                solved=self.solve(ops,r.get("prep_precedes",[]),True)
                if not solved:
                    return self.no_route()
                benches[i]=solved
                r["prep"]=[op for _,op,_ in solved]
                if "prep_precedes" in r:
                    mapping={j+1:n for n,(j,_,_) in enumerate(solved,1)}
                    r["prep_precedes"]=[[mapping[u],mapping[v]] for u,v in r["prep_precedes"]]
        solved=self.solve(rows,edges)
        if not solved:
            return self.no_route()
        moves=[op for _,op,_ in solved]
        actions=list(sequence(moves,self.parts))
        mapping={j+1:n for n,(j,_,_) in enumerate(solved,1)}
        precedes=[[mapping[u],mapping[v]] for u,v in edges]
        sources=[]
        for n,(i,op,source) in enumerate(solved,1):
            for b,(j,prep,src) in enumerate(benches.get(i,[]),1):
                sources.append(dict(step=n,original_step=i+1,bench=b,original_bench=j+1,
                                    source=src,parts=prep["ids"]))
            sources.append(dict(step=n,original_step=i+1,bench=None,source=source,parts=op["ids"]))
        ctr=Counter(x["source"] for x in sources)
        self.stats.update(generated=ctr["generated"]+ctr["detour"],certified=ctr["certified"],
                          detours=ctr["detour"],checked_input=ctr["checked_input"],actions=len(actions),
                          reordered=any(x["step"]!=x["original_step"] or
                                        x["bench"]!=x.get("original_bench") for x in sources))
        require(all(u<v for u,v in precedes),"先后关系映射错误。")
        for n,k,op,_ in actions:
            if op["method"]=="stock" and set(op["ids"]) not in map(set,self.a.get("supplied",[])):
                self.warnings.append(item("insert","@plan","unknown","planner.stock",
                    "路径假定库存组已预装，供货状态未核实。","核实组内连接与供货，勿按散件直接执行。",
                    parts=op["ids"],step=n,bench=k))
        if self.stats["certified"]:
            self.warnings.append(item("insert","@plan","warning","planner.reuse",
                "部分动作沿用已核对的外部证据。","只对新生成和复算的段使用本次扫掠结论。"))
        if any(p.get("display_only") for p in self.parts.values()):
            self.warnings.append(item("insert","@plan","unknown","planner.display",
                "路径包含展示件。","单列展示状态与实物装配范围。"))
        state="unknown" if any(x["status"]=="unknown" for x in self.warnings) else (
              "warning" if self.warnings else "pass")
        return self.result(state,moves,precedes,sources)

    def no_route(self):
        # A failed finite search alone is not a proof of infeasibility. When
        # the final rigid solids themselves intersect, however, no reordering
        # can repair the specified terminal placement.
        if not self.proof:
            seen=set()
            for hit in self.hits:
                ids=hit["parts"]
                if len(ids)!=2 or hit["status"]!="blocked" or tuple(ids) in seen:
                    continue
                seen.add(tuple(ids))
                if any(i in self.special_parts for i in ids):
                    continue
                end=self.geo.edge(*ids,ZERO,ZERO)
                if end and end["status"]=="blocked":
                    return self.failure("blocked","planner.final",
                        f"终态实体 {ids} 相交，调整装配路径无法解除。",
                        "锁定标准件，检查装配基准并在冲突的定制件增设避让或调整止口。",
                        ids)
        code="planner.unresolved" if self.uncertain else "planner.no_route"
        return self.failure("unknown",code,"有限候选与当前位置未找到已验证的完整装配路线。",
                            "检查碰撞对，调整先后、分件、入口或增加候选方向。未穷举旋转与柔性动作。",self.active)

    def failure(self,status,code,detail,action,ids):
        self.warnings.append(item("insert","@plan",status,code,detail,action,parts=list(ids)))
        return self.result(status,[],[],[])

    def result(self,state,moves,precedes,sources):
        if moves:
            self.warnings.insert(0,item("insert","@plan","pass","planner.path",
                f"获得 {len(moves)} 步候选，{self.stats['generated']} 个动作采用新路径。",
                "重新核对紧固工具、支撑、预装状态、手部空间及受载验证。"))
        return dict(status=state,findings=self.warnings,moves=moves,precedes=precedes,sources=sources,
                    stats=self.stats,blockers=self.hits,policy=self.policy,
                    verified_geometry=bool(moves and not self.stats["certified"]),
                    evidence_sha256=self.proof["report_sha256"] if self.proof else None)


def plan(case,ctx):
    """Search a complete nominal translational sequence. Never overwrite the input recipe."""
    planner=None
    try:
        planner=Planner(case,ctx)
        data=planner.execute()
    except Limit as exc:
        data=planner.failure("unknown","planner.budget",f"搜索达到预算 {exc}。",
                             "缩小分组或补充方向约束后继续搜索。",planner.active)
    except Conflict as exc:
        data=planner.failure("blocked","planner.conflict",str(exc),"修改约束或拆分预装组。",exc.parts)
    except Exception as exc:
        finding=item("insert","@plan","unknown","planner.input",str(exc)[:300],
                     "核对版本、组别、先后约束、几何和输入路径。")
        data=dict(status="unknown",findings=[finding],moves=[],precedes=[],sources=[],
                  stats=planner.stats if planner else {},blockers=[],verified_geometry=False)
    data.update(schema="simplecam.route/1",physical_release=False)
    return data
