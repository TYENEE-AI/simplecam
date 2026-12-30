"""Reconcile task evidence and prove the distinct approach / working states of a tool."""
from copy import deepcopy
from math import dist
from .common import digest,require,key_by_id


def terminal(case,ctx,spec,solids,step,prep,row):
    """Only the declared coaxial tip may touch its target, at the very end of the stroke."""
    if ctx['stage']!='check' or prep is not None or row['pending'] or spec.get('clearance_mm',0)!=0:
        return row
    bolt=spec['after']
    links=[l for l in case['assembly'].get('links',[]) if l.get('bolt')==bolt and l['kind']=='thread']
    if len(links)!=1:return row
    link=links[0]
    key=link['id']
    paths=case['dfma'].get('paths',{}).get(key,[])+case.get('closure',{}).get('connections',{}).get(
        'specs',{}).get(key,{}).get('paths',[])
    drivers=[p for p in paths if p['kind']=='driver']
    tools=spec['tools']
    if len(drivers)!=1 or not any(t['role']=='driver' for t in tools):return row
    from .obligations import _access as reach
    from .process_design import _access
    path=drivers[0]
    desc=case['assembly']['tools'][bolt]
    try:result=reach(case,ctx,link,path,desc)
    except (KeyError,ValueError):return row
    if result['status']!='pass':return row
    require(path['step']==step and result['checked']==sorted(solids),'different installed state')
    driver=next(t for t in tools if t['role']=='driver')
    axis=driver['axis'];a=max(range(3),key=lambda i:abs(axis[i]))
    require(abs(axis[a])==1 and sum(map(abs,axis))==1,'axis-aligned terminal required')
    seg=driver['segments'][0]
    require(seg['diameter_mm']==desc['diameter_mm'],'driver diameter mismatch')
    b=solids[bolt].bounding_box()
    center=list(b.center());center[a]=list(b.max if axis[a]>0 else b.min)[a]
    # The whole sweep is in the exterior half-space of the actual STEP. A slot,
    # an off-axis contact or a smaller handle cannot excuse an earlier collision.
    origin=driver['origin_mm'];offset=(origin[a]-center[a])*axis[a]
    work=list(origin);work[a]=center[a]
    require(offset>=-1.e-7 and dist(work,center)<1.e-6 and
            all(v[a]*axis[a]>=0 and sum(map(abs,v))==abs(v[a])for v in path['offsets_mm']),
            'driver and work path must share the outward bolt axis')
    roles=spec.get('required_roles',['driver','counterhold'])
    require('driver' in roles,'driver role not required')
    def shifted(delta):
        # Keep the same exterior start plane and all tool and handle dimensions.
        ts=deepcopy(tools);t=next(z for z in ts if z['role']=='driver')
        t['origin_mm'][a]=work[a]+axis[a]*delta
        t['reach_mm']+=offset-delta
        return _access(ts,roles,solids,'check',0)
    end=shifted(0)
    hits=end['interferences']
    if end['pending'] or len(hits)!=1 or not (
        hits[0]['role']=='driver' and hits[0]['segment']==seg['id'] and hits[0]['obstacle']==bolt
        and hits[0].get('gap_mm',1)<1.e-7 and hits[0]['intersection_mm3']==0):
        return dict(row,status=end['status'] if hits else 'unknown',terminal_failure=end)
    # This numerical split is not an assembly tolerance. The final approach through
    # the split is included in the full work sweep above, with every handle present.
    stop=offset if offset>1.e-6 else 1.e-4
    approach=shifted(stop)
    require(approach['status']=='pass' and approach['approach_order']==end['approach_order'],
            'no common collision-free tool approach order')
    if row['interferences'] and row['interferences']!=hits:return row
    witness=dict(task='driver/'+key,target=bolt,work_origin_mm=work,approach_offset_mm=stop,
                 checked=result['checked'],work=end,approach=approach,driver=result,
                 original_status=row['status'],original_interferences=row['interferences'])
    return dict(row,status='pass',interferences=[],terminal=witness)


def task_index(doc):
    """Only current, check-stage tasks are positive witnesses. 1.2 emitted alerts only."""
    q=doc.get('obligations',{})
    if not q or doc.get('stage')!='check' or q.get('stage')!='check' or not doc.get('case_sha256') or (
            doc['case_sha256']!=q.get('case_sha256')):return {}
    return {k:t for k,t in key_by_id(q['tasks']).items() if t['kind']!='commitment' and
            k==t['kind']+'/'+t['target'] and t.get('scope_sha256')==digest([doc['case_sha256'],k,'check'])}


def positives(doc):
    for k,t in task_index(doc).items():
        if t['status']=='pass' and t.get('evidence'):
            yield dict(code='dfma.'+t['kind'],target=t['target'],parts=t['parts'],status='pass',
                       issue_id=k,obligation=k,question=t.get('question'),owner=t['owner'])


def station_check(doc,k):
    process=doc.get('process',{})
    if process.get('stage')!='check' or process.get('case_sha256')!=doc.get('case_sha256'):return {}
    rows=[x for x in process['checks'] if x['kind']=='tools' and x['id']==k]
    return rows[0] if len(rows)==1 else {}


def same_policy(before,after):
    """Separate a verified approach endpoint from actual changes in policy or equipment."""
    old=before.get('rules',{});new=after.get('rules',{})
    if not old or not new:return False
    if old['active_sha256']==new['active_sha256']:return True
    if not all(b.get('selection') and digest(b['selection'])==b['active_sha256'] for b in (old,new)):return False
    selection=deepcopy(new['selection'])
    stations=selection.get('process',{}).get('tools',[])
    for station in stations:
        checked=station_check(after,station['id']);proof=checked.get('terminal')
        if not proof or checked['status']!='pass':continue
        prior=station_check(before,station['id'])
        if not prior or prior['installed']!=checked['installed'] or prior['step']!=checked['step']:continue
        if prior['tools_sha256']==checked['tools_sha256']:continue
        orig=key_by_id(old['selection'].get('process',{}).get('tools',[])).get(station['id'])
        if not orig or prior['tools_sha256']!=digest(orig['tools']) or prior.get('pending'):continue
        targets=[t for t in orig['tools'] if t.get('role')=='driver']
        if len(targets)!=1:continue
        old_tip=targets[0]
        axis=old_tip['axis']
        delta=[a-b for a,b in zip(old_tip['origin_mm'],proof['work_origin_mm'])]
        if sum(a*x for a,x in zip(axis,delta)) < -1.e-7 or any(
                not a and abs(x)>1.e-7 for a,x in zip(axis,delta)):continue
        for t in station['tools']:
            if t['role']=='driver':t['origin_mm']=old_tip['origin_mm']
    return digest(selection)==old['active_sha256']


def task_changed(a,b):
    if not a or not b:return True
    if a.get('kind')=='calibration' and a.get('status') in ('pass','warning') and (
            not a.get('geometry_sha256') or a['geometry_sha256']!=b.get('geometry_sha256')):return True
    return any(a.get(k)!=b.get(k)for k in ('id','kind','target','parts','owner')) or bool(
        a.get('criteria_sha256') and a['criteria_sha256']!=b.get('criteria_sha256'))


def recheck_tool(before,after,k):
    old=station_check(before,k);new=station_check(after,k)
    if not old or not new or new['status']!='pass' or not new.get('tested'):return False
    if any(old.get(key)!=new.get(key) for key in ('installed','step','prep','required_roles')):return False
    witness=new.get('terminal')
    if witness:
        t=task_index(after).get(witness['task'])
        return bool(t and t['status']=='pass' and witness['driver'] in t.get('evidence',[]) and
                    witness['checked']==sorted(new['installed']) and witness['approach']['status']=='pass')
    return old['tools_sha256']==new['tools_sha256'] and not old.get('terminal')
