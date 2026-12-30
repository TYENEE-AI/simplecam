"""Finite pre-CAD design search. Functions occupy conservative cells in the assembly frame."""
from collections import Counter
from functools import lru_cache
from itertools import product
from math import prod
from pathlib import Path
from .common import read, digest, require, key_by_id, number
from .capability import profile
from .geometry import overlap, vec, ZERO
from .joining import catalogue
from . import synthesis,domain

ASSET=Path(__file__).resolve().parents[2]/'assets'/'dfam.json'
DIRECTIONS=('+Z','-Z','+Y','-Y','+X','-X')
DEFAULT=('integral','snap','connector','screw')
COSTS=('uncertain','support_sites','tools','pieces','joints','edits','height_mm','footprint_mm2')

def cost_keys(spec,legacy=False):
    return (COSTS+(synthesis.COSTS if 'synthesis' in spec else ())+
            (domain.COSTS if not legacy and domain.active(spec) else ()))

def unit(d):
    return [int(k==d[1])*(1 if d[0]=='+' else -1) for k in 'XYZ']

def box(b):
    require(len(b)==2 and all(vec(x) for x in b) and all(a<c for a,c in zip(*b)), 'invalid spatial cell')

def flags(r,*keys):
    require(all(type(r[k]) is bool for k in keys if k in r),'expected boolean '+r['id'])

def directions(d):
    require(isinstance(d,list) and d and len(d)==len(set(d)) and set(d)<=set(DIRECTIONS),'expected signed axes')

def validate(spec):
    require(spec['schema']=='simplecam.concept/1' and spec['project'] and spec['intent'],'concept identity')
    cfg,notes=profile(spec['machine'])
    require(cfg['process']=='fdm' and all(cfg.get(k) for k in ('usable_mm','nozzle_mm','layer_mm')),
            'concept requires an FDM envelope, nozzle and layer')
    f=key_by_id(spec['functions'])
    joints=key_by_id(spec['interfaces'])
    require(0<len(f)<=32 and spec['base'] in f and len(joints)<=64,'scope the concept to a functional assembly')
    for k,r in f.items():
        require(r['role'] and isinstance(r['role'],str),'functional role missing')
        box(r['box_mm'])
        flags(r,'solid')
        if 'stock_sha256' in r:
            h=r['stock_sha256']
            require(len(h)==64 and all(x in '0123456789abcdef' for x in h),'stock identity')
            require(not r.get('features') and 'up' not in r,'stock is never printed')
        else:
            require(r.get('material'),'material required')
            if 'up' in r:directions(r['up'])
        if 'entry' in r:directions(r['entry'])
        for a in key_by_id(r.get('features',[])).values():
            flags(a,'vertical','access','functional','relief','loaded')
            require(a['kind'] in ('bore','roof','load') and a['axis'] in 'XYZ' and len(a['axis'])==1,'feature type or axis')
            if a['kind']=='roof':require(a['down'] in DIRECTIONS and a['axis']==a['down'][1],'roof exterior direction')
            if a['kind']=='load':require(number(a['max_abs_z']) and 0<=a['max_abs_z']<=1,'load limit')
            if 'clearance_mm' in a:box(a['clearance_mm'])
    graph={k:{k} for k in f}
    methods=catalogue()['methods']
    for j in joints.values():
        pair=j['pair']
        require(len(pair)==2 and len(set(pair))==2 and set(pair)<=f.keys(),'interface endpoints')
        a,b=pair
        graph[a].add(b);graph[b].add(a)
        flags(j,'moving','service','continuous','seam','loaded','mechanical_only')
        require('moving'in j and 'service'in j,'explicit relative motion and service required')
        modes=j.get('methods',DEFAULT)
        require(modes and len(set(modes))==len(modes) and set(modes)<=methods.keys(),'unknown joining method')
        if 'require' in j:require(j['require'] in modes,'required method not offered')
        if 'entry'in j:directions(j['entry'])
        if 'tool_mm'in j:box(j['tool_mm'])
        for key in ('driver_mm','access_mm'):
            if key in j:require(number(j[key]) and j[key]>0,key)
        for name,values in j.get('facts',{}).items():
            require(name in modes and set(values)<=set(methods[name]['requires']) and
                    all(type(x)is bool for x in values.values()),'unknown method or joining fact')
    reached={spec['base']}
    for _ in f:reached=set.union(*(graph[x]for x in reached))
    require(reached==set(f),'disconnected functions, declare the missing interfaces')
    for e in spec.get('before',[]):require(len(e)==2 and len(set(e))==2 and set(e)<=f.keys(),'precedence pair')
    for r in key_by_id(spec.get('reserves',[])).values():
        box(r['box_mm'])
        require(r['purpose'] and set(r.get('allow',[]))<=f.keys(),'invalid reserved space')
    for v in spec.get('variables',[]):
        require(v['function']in f and 'stock_sha256'not in f[v['function']] and v['name'],'editable function required')
        lo,hi=v['limits_mm']
        require(number(lo) and number(hi) and hi>=lo,'invalid parameter range')
    return f,joints,cfg,notes

def method_reason(j,m,f):
    a,b=[f[k]for k in j['pair']]
    if m!=j.get('require',m):return 'owner_method'
    if m=='integral':
        if any('stock_sha256'in p for p in (a,b)):return 'locked_stock'
        if j['moving']:return 'relative_motion'
        if j['service']:return 'service'
        if a['material']!=b['material']:return 'material'
        if not j.get('continuous'):return 'no_continuous_region'
        spans=[min(h,k)-max(l,m)for l,h,m,k in zip(*a['box_mm'],*b['box_mm'])]
        if min(spans)<0 or sum(x>0 for x in spans)<2:return 'add_bridge_region'
    elif not j.get('seam',True):return 'protected_seam'
    if m=='adhesive':
        if j.get('mechanical_only',True) or j['service'] or j['moving'] or not j.get('exception') or any('stock_sha256'in p for p in (a,b)):
            return 'bond_forbidden'
    if m=='screw' and j.get('driver_mm',0)>=j.get('access_mm',float('inf')):return 'tool_diameter'
    if False in j.get('facts',{}).get(m,{}).values():return 'method_conflict'

def partition(f,joints,choice):
    groups={k:frozenset([k])for k in f}
    for k,j in joints.items():
        if choice[k]!='integral':continue
        a,b=j['pair'];both=groups[a]|groups[b]
        for x in both:groups[x]=both
    for k,j in joints.items():
        a,b=j['pair']
        if (groups[a]==groups[b])!=(choice[k]=='integral'):return None
    return {k:tuple(sorted(v)) for k,v in groups.items()}

def extent(cells):
    return [[fn(b[s][i]for b in cells) for i in range(3)]for s,fn in enumerate((min,max))]

def frames(up):
    """Two possible footprints per up direction, no reflections."""
    z=unit(up)
    for x in (unit(d)for d in ('+X','+Y','+Z')if d[1]!=up[1]):
        yield [x,[z[i-2]*x[i-1]-z[i-1]*x[i-2]for i in range(3)],z]

def pose_options(members,f,cfg,why,roofs=None):
    pieces=[f[x] for x in members]
    if 'stock_sha256' in pieces[0]:return [dict(members=list(members),stock=True)]
    b=extent([p['box_mm']for p in pieces])
    dims=[round(h-l,8)for l,h in zip(*b)]
    out=[]
    for up in DIRECTIONS:
        if any(up not in p.get('up',DIRECTIONS) for p in pieces):
            why['up_limit']+=1;continue
        for rotation in frames(up):
            size=[dims[next(i for i,v in enumerate(r) if v)] for r in rotation]
            if all(x<=y+1e-8 for x,y in zip(size,cfg['usable_mm'])):break
        else:
            why['envelope']+=1;continue
        actions=[];bad=[];todo=[]
        for p in pieces:
            for a in p.get('features',[]):
                loc=p['id']+'/'+a['id']
                parallel=a['axis']==up[1]
                if a['kind']=='load':
                    if int(parallel)>a['max_abs_z']:bad.append('load_axis')
                    continue
                if a['kind']=='bore' and parallel:continue
                if a['kind']=='roof' and a['down']==up:continue
                if a['kind']=='roof' and not parallel:continue
                if a.get('vertical'):bad.append('critical_axis');continue
                # Only designated non-working, non-loaded roofs may change section.
                if a['kind']=='roof' and a.get('relief') and a.get('functional') is False and a.get('loaded') is False:
                    if roofs and loc in roofs and roofs[loc].get('conflict'):
                        bad.append('relief_space');continue
                    actions.append(dict(at=loc,pattern='relief'));todo.append(loc+'/relief');continue
                if a.get('access')is False:bad.append('trapped_support');continue
                clear=a.get('clearance_mm')
                if clear and any(q!=p['id'] and overlap(clear,f[q]['box_mm'],ZERO,ZERO)for q in members):
                    bad.append('removal_corridor');continue
                if not a.get('access') or not clear:todo.append(loc+'/removal')
                actions.append(dict(at=loc,pattern='clear'))
        if bad:why.update(set(bad));continue
        out.append(dict(members=list(members),stock=False,up=up,rotation=rotation,
                        material=pieces[0]['material'],bounds_mm=size,actions=actions,pending=todo))
    return out

def route(spec,f,joints,choice,groups,why):
    """Memoized assembly prefix search. Corridors are checked when the second end arrives."""
    start=groups[spec['base']]
    unique=sorted(set(groups.values()))
    limits=extent([r['box_mm'] for r in f.values()])
    distance=max(b-a for a,b in zip(*limits))+1
    before=spec.get('before',[])
    if any(groups[b]==start or groups[a]==groups[b] for a,b in before):
        why['precedence']+=1;return
    count=0
    @lru_cache(None)
    def search(done):
        nonlocal count
        if len(done)==len(f):return (0,[])
        count+=1
        if count>1024:raise OverflowError
        best=None
        for g in unique:
            if g[0] in done:continue
            if any(y in g and x not in done for x,y in before):continue
            active=[j for j in joints.values() if set(j['pair'])&done and set(j['pair'])&set(g)]
            if not active:continue
            entry=set(DIRECTIONS)
            for k in g:entry.intersection_update(f[k].get('entry',DIRECTIONS))
            for j in active:entry.intersection_update(j.get('entry',DIRECTIONS))
            if not entry:why['entry_axis']+=1;continue
            tools=[]
            for j in active:
                if choice[j['id']]!='screw' or 'tool_mm' not in j:continue
                for k in sorted((done|set(g))-set(j['pair'])):
                    if overlap(j['tool_mm'],f[k]['box_mm'],ZERO,ZERO):
                        tools.append((k,j['id']))
            if any(f[k].get('solid') for k,_ in tools):
                why['tool_blocked']+=1;continue
            for d in DIRECTIONS:
                if d not in entry:continue
                off=[i*distance for i in unit(d)]
                collisions=[];unclear=['tool/'+j+'/'+k for k,j in tools]
                for k in g:
                    for old in sorted(done):
                        hit=overlap(f[k]['box_mm'],f[old]['box_mm'],off,ZERO)
                        if not hit:continue
                        if f[k].get('solid') and f[old].get('solid'):collisions.append([k,old])
                        else:unclear.append('sweep/'+k+'/'+old)
                if collisions:why['insertion_collision']+=1;continue
                tail=search(done|frozenset(g))
                if tail is None:continue
                score=len(unclear)+tail[0]
                step=dict(members=list(g),entry=d,offset_mm=off,pending=unclear,
                          engage=[j['id']for j in active])
                if best is None or score<best[0]:best=score,[step]+tail[1]
                if score==0:return best
        return best
    answer=search(frozenset(start))
    if answer is None:why['no_sequence']+=1;return
    return [dict(members=list(start),entry=None,offset_mm=[0,0,0],engage=[],pending=[])]+answer[1]

def candidate(choice,options,steps,joints,methods,pending,compiled=None):
    needs=pending+[x for s in steps for x in s['pending']]
    actions=[];tools=set();seams=0
    for k,m in choice.items():
        j=joints[k]
        if m!='integral':seams+=1
        if m=='screw':
            tools.add(j.get('tool','driver'))
            if not {'tool_mm','driver_mm','access_mm'}<=j.keys():needs.append(k+'/tool')
        if m=='adhesive':needs.append(k+'/approval')
        if j['moving']:needs.append(k+'/travel')
        if j.get('loaded'):needs.append(k+'/load')
        if j['service']:needs.append(k+'/release')
        facts=j.get('facts',{}).get(m,{})
        needs.extend(k+'/'+x for x in methods[m]['requires'] if not facts.get(x))
        actions.append(dict(at=k,pattern=m))
    height=area=0
    for o in options:
        if o['stock']:continue
        w,d,h=o['bounds_mm']
        height+=h;area+=w*d
        needs.extend(o['pending']);actions.extend(o['actions'])
        if o['up']!='+Z':actions.append(dict(at=o['members'],pattern='reorient'))
    needs=sorted(set(needs))
    row=dict(groups=list(options),methods=choice,steps=steps,actions=actions)
    costs=dict(uncertain=len({request.split('/')[0] for request in needs}),support_sites=sum(a['pattern']=='clear'for a in actions),
               tools=len(tools),pieces=sum(not o['stock'] for o in options),joints=seams,
               edits=sum(a['pattern']=='relief'for a in actions),height_mm=round(height,6),footprint_mm2=round(area,6))
    if compiled is not None:
        row['synthesis']=synthesis.attach(compiled,row,joints,costs,needs)
        needs=sorted(set(needs))
        costs['uncertain']=len({request.split('/')[0] for request in needs})
    return dict(id=digest(row)[:20],**row,pending=needs,cost=costs)

def dominates(a,b):
    return a!=b and a.keys()==b.keys() and all(a[k]<=b[k]for k in a)

def solve(spec,*,legacy=False):
    """Return sampled options and the attempted and rejected combinations."""
    f,joints,cfg,notes=validate(spec)
    compiled=synthesis.prepare(spec['synthesis'],f,joints,cfg,DEFAULT) if 'synthesis' in spec else None
    extended=domain.active(spec) and not legacy
    styles=domain.prepare(spec,f,joints,compiled,DEFAULT) if extended else []
    patterns=read(ASSET)
    methods=catalogue()['methods']
    budget=spec.get('budget',512)
    require(type(budget)is int and 1<=budget<=4096,'budget 1..4096')
    exclusions=[];rows=[];pending=[];why=Counter()
    for r in spec.get('reserves',[]):
        for k,p in f.items():
            if k not in r.get('allow',[]) and overlap(r['box_mm'],p['box_mm'],ZERO,ZERO):
                if p.get('solid'):exclusions.append(dict(at=k,reason='reserve',region=r['id']))
                else:pending.append(k+'/reserve/'+r['id'])
    options=[]
    for k,j in joints.items():
        good=[]
        for m in j.get('methods',DEFAULT):
            reason=method_reason(j,m,f)
            if not reason and compiled is not None:
                detail=compiled['interfaces'].get((k,m),{})
                if detail.get('conflict'):
                    exclusions.append(dict(at=k,method=m,reason=detail['conflict'],synthesis=detail))
                    continue
            if reason:exclusions.append(dict(at=k,method=m,reason=reason))
            else:good.append(m)
        # An adhesive exception cannot compete with an available mechanical route.
        if 'adhesive'in good and len(good)>1:good.remove('adhesive')
        options.append(good)
    total=prod(map(len,options))
    complete=True;tried=0;rejected=[];families=[]
    if any(n['status']=='blocked'for n in notes) or any(e['reason']=='reserve' for e in exclusions):
        total=0;why['hard_constraint']+=1
    if total:
        for combo in product(*options):
            if tried>=budget:complete=False;break
            tried+=1
            choice=dict(zip(joints,combo))
            groups=partition(f,joints,choice)
            failed=Counter()
            if groups is None:failed['coupled_seam']+=1
            else:
                keys=sorted(set(groups.values()))
                poses=[pose_options(g,f,cfg,failed,compiled and compiled['roofs'])for g in keys]
                if all(poses):
                    try:steps=route(spec,f,joints,choice,groups,failed)
                    except OverflowError:steps=None;complete=False;failed['route_budget']+=1
                    if steps:
                        families.append((choice,steps,product(*poses,*styles)))
                        why.update(failed)
                        continue
            why.update(failed)
            if len(rejected)<48:rejected.append(dict(methods=choice,reasons=dict(failed)))
    # Round-robin across methods. A family with many poses must not consume the budget.
    attempts=0
    while families:
        remaining=[]
        for choice,steps,it in families:
            items=next(it,None)
            if items is not None:
                if attempts==budget:
                    complete=False;remaining=[];break
                attempts+=1
                n=len(items)-len(styles)
                row=candidate(choice,items[:n],steps,joints,methods,pending,compiled)
                remaining.append((choice,steps,it))
                if extended or 'process' in spec:
                    issues=domain.evaluate(spec,row,items[n:],f,joints,cfg.get('tolerances',{})) if extended else []
                    if not issues and 'process' in spec:
                        from .process_design import concept as screen
                        row['process']=p=screen(spec,row)
                        row['pending'].extend(p['pending'])
                        if p['status']=='blocked':
                            issues.append(dict(reason='process',conflicts=p['conflicts']))
                    if issues:
                        why.update(i['reason'] for i in issues)
                        if len(rejected)<48:rejected.append(dict(methods=choice,conflicts=issues))
                        continue
                    row['pending']=sorted(set(row['pending']))
                    row['cost']['uncertain']=len({x.split('/')[0] for x in row['pending']})
                    row['id']=digest({k:v for k,v in row.items() if k not in ('id','pending','cost')})[:20]
                rows.append(row)
        families=remaining
    if compiled is not None:
        exclusions.extend(dict(at=k,reason='relief_space',synthesis=d)for k,d in compiled['roofs'].items()if d.get('conflict'))
    return dict(schema='simplecam.options/1',spec_sha256=digest(spec),patterns_sha256=digest(patterns),
                hardware_sha256=digest(methods),profile_sha256=digest(cfg),device=notes,
                method_combinations=total,examined=tried,coverage='bounded'if not complete else 'enumerated',
                eliminated=exclusions,rejections=rejected,reasons=dict(why),options=rows,physical_release=False)
