"""Route concept requirements to existing engines. Recompute from the current run only."""
import math
from .common import STATES, digest, item, key_by_id, number, require
from .geometry import vec


from . import authority

def _unit(axis):
    if isinstance(axis,str):
        require(axis in ('+X','-X','+Y','-Y','+Z','-Z'),'signed load axis')
        return [int(a==axis[1])*(1 if axis[0]=='+' else -1) for a in 'XYZ']
    require(vec(axis) and abs(math.hypot(*axis)-1)<1e-7,'unit load direction')
    return list(axis)


def _load_id(load):
    return load.get('id',load['target']+('/'+load['role'] if load.get('role') else ''))


def validate_loads(spec):
    """World directions. A missing displacement limit requests evidence, never a pass."""
    loads=spec.get('loads',[])
    require(isinstance(loads,list),'loads must be a list')
    if not loads:return
    members=key_by_id(spec['functions'])
    seen=set()
    for q in loads:
        require(isinstance(q,dict) and isinstance(q.get('target'),str) and q['target'] in members,
                'load needs a functional target')
        require(number(q.get('N')) and q['N']>0,'positive force in N')
        _unit(q.get('direction'))
        require(isinstance(q.get('role',''),str),'load role')
        k=_load_id(q)
        require(isinstance(k,str) and k.strip() and k not in seen,'missing or duplicate load id')
        seen.add(k)
        if q.get('limit_mm') is not None:
            require(number(q['limit_mm']) and q['limit_mm']>0,'positive displacement limit')
        if 'point_mm' in q:require(vec(q['point_mm']),'world load point')
        if 'interface' in q:
            joint=key_by_id(spec.get('interfaces',[])).get(q['interface'],{})
            require(q['target'] in joint.get('pair',[]),'load does not belong to specified joint')


def load_requests(case):
    doc=case.get('dfam',{});spec=doc.get('spec',{})
    validate_loads(spec)
    req=[]
    for q in spec.get('loads',[]):
        part=doc['bindings'][q['target']]
        value=dict(id=_load_id(q),part=part,requirement=q,
                   force_world_n=[v*q['N'] for v in _unit(q['direction'])])
        for task in doc.get('selection',{}).get('domain',{}).get('loads',[]):
            if task['load']==value['id']:value['task_sha256']=task['task_sha256']
        req.append(dict(value,requirement_sha256=digest(value)))
    for link in case.get('dfma',{}).get('transmissions',[]):
        if 'torque_Nmm' not in link:continue
        demand=dict(kind='transmission_torque',drive=link,units='N mm',requires=[
            'bearing faces','contact compliance','hub strength','service cycle'])
        value=dict(id='torque/'+link['id'],part=link['hub'],requirement=demand)
        req.append(dict(value,requirement_sha256=digest(value)))
    key_by_id(req)
    return req


def _load_result(req,check,part,result):
    """Compare a single named static force. Check the actual local model, not just its label."""
    if req['requirement'].get('kind')=='transmission_torque':
        return 'unknown','requires_contact_case'
    if not check:return 'unknown','missing_check'
    if check.get('part')!=req['part']:return 'blocked','target_changed'
    condition=check.get('condition',{})
    model=condition.get('model',{})
    mark=condition.get('requirement_sha256')
    if mark and mark!=req['requirement_sha256']:return 'blocked','requirement_changed'
    q=req['requirement']
    allowed=q.get('limit_mm')
    limit=model.get('criteria',{}).get('max_displacement_mm')
    if allowed is not None and limit is not None and limit!=allowed:return 'blocked','limit_changed'
    loads=model.get('loads',[])
    if len(loads)!=1:return 'unknown','single_static_case_required'
    load=loads[0];force=load.get('total_force_n');m=part.get('matrix_mm')
    if not vec(force) or not m or len(m)!=4 or any(len(r)!=4 or not all(map(number,r)) for r in m):
        return 'unknown','missing_force_or_frame'
    def world(v,point=False):
        return [sum(x*y for x,y in zip(row[:3],v))+(row[3] if point else 0) for row in m[:3]]
    if math.dist(world(force),req['force_world_n'])>1e-7:return 'blocked','force_changed'
    if 'point_mm'in q:
        loc=load.get('application_point_mm')
        if not vec(loc):return 'unknown','missing_location'
        if math.dist(world(loc,True),q['point_mm'])>1e-6:return 'blocked','location_changed'
    if q.get('region') and load.get('selector',{}).get('name')!=q['region']:return 'blocked','region_changed'
    if not mark or allowed is None or limit is None:return 'unknown','missing_binding_or_limit'
    if (not result.get('result_sha256') or result.get('part')!=req['part'] or result.get('limit_mm')!=limit
        or not result.get('scope_sha256') or result['scope_sha256']!=check.get('evidence',{}).get('scope_sha256')
        or result['result_sha256']!=check.get('evidence',{}).get('result',{}).get('sha256')):
        return 'unknown','missing_scoped_result'
    if q.get('metric','max_displacement_mm')!='max_displacement_mm':
        return 'unknown','unsupported_criterion'
    return result['status'],'scoped_static_check'


def _access(case,ctx,link,path,tool):
    """A path proves its own declared envelope only. Size-only checks cannot close this task."""
    from .connections import access
    op=path['kind']
    require(op in ('driver','withdraw'),'driver or withdraw expected')
    if op=='driver':
        model=path['envelope']
        require(link.get('bolt') and tool.get('diameter_mm') and path.get('diameter_mm',tool['diameter_mm'])==tool['diameter_mm'],
                'expected tool diameter and bolt')
        require(type(path['step'])is int and 1<=path['step']<=len(case['assembly']['moves']),'tool step')
        require(link['bolt'] in case['assembly']['moves'][path['step']-1]['ids'],'wrong tool step')
        def bounds(part):
            if part.get('file') and ctx['stage']=='check':
                from .geometry import step_shape
                b=step_shape(part,ctx['root']).bounding_box()
                return list(b.min),list(b.max)
            low,high=part['aabb_mm']
            require(vec(low) and vec(high) and all(x<y for x,y in zip(low,high)),'tool or bolt bounds')
            return low,high
        # Require the working end to reach the head. A clear path elsewhere is irrelevant.
        lo,hi=bounds(model)
        a,b=bounds(ctx['parts'][link['bolt']])
        v=path['offsets_mm'][-2]
        axis=max(range(3),key=lambda i:abs(v[i]))
        require(all(hi[i]-lo[i]>=tool['diameter_mm']-1e-8 for i in range(3)if i!=axis),'tool box undersized')
        require(all(lo[i]-1e-6<=(a[i]+b[i])/2<=hi[i]+1e-6 for i in range(3) if i!=axis)
                and abs((lo[axis]-b[axis]) if v[axis]>0 else (hi[axis]-a[axis]))<=1e-5,
                'tool end does not reach the bolt head plane')
    # A plan must not borrow geometry from an earlier release.
    if ctx['stage']=='plan':
        parts={k:{a:b for a,b in p.items() if a!='file'} for k,p in ctx['parts'].items()}
        ctx=dict(ctx,parts=parts)
        if op=='driver' and model.get('file'):return dict(status='unknown',missing='tool STEP awaits check')
    r=access(case,ctx,link,path)
    if r['status']=='pass' and ctx['stage']=='plan':r.update(status='unknown',screen='proxy_only')
    return r


def assess(case,ctx,findings):
    """Return stable task identities and fresh evidence scopes. No solver or export calls."""
    full='dfma'in case
    cfg=case.get('dfma',{})
    require(isinstance(cfg,dict),'dfma must be a mapping')
    doc=case.get('dfam',{});spec=doc.get('spec',{})
    ass=case.get('assembly',{})
    parts=ctx['parts'];stage=ctx.get('stage','plan')
    state=ctx.get('results',{}) if stage=='check' else {}
    checks=key_by_id(case.get('codesign',{}).get('coupling',{}).get('checks',[]))
    actual=state.get('coupling',{}).get('checks',{})
    joints=key_by_id(spec.get('interfaces',[]))
    links=key_by_id(ass.get('links',[]))
    tasks=[];rows=[]
    fingerprint=digest(case)
    def add(kind,key,members,question,owner,action,detail,*,status='unknown',evidence=None):
        who=sorted(set(members))
        tid=kind+'/'+key
        task=dict(id=tid,kind=kind,target=key,parts=who,owner=owner,action=action,
                  detail=detail,status=status,scope_sha256=digest([fingerprint,tid,stage]))
        task['question']=question
        # Keep identity and requirement stable across releases, separate from the new witness.
        link=links.get(key,{})
        requirement=[joints.get(key),link]
        if kind=='driver':requirement.append(ass.get('tools',{}).get(link.get('bolt')))
        if kind=='load':
            requirement.append((evidence or {}).get('request',{}).get('requirement'))
            requirement.append({k:v for k,v in checks.get(key,{}).items() if k!='evidence'})
        if kind=='phases':
            requirement.append(cfg.get('states'))
        if kind=='calibration':
            # CAD identity scopes observations, not the unmeasured functional target.
            part=parts[who[0]]
            fits=[f for f in case.get('fits',[]) if key==f['id']+'/'+who[0]]
            requirement.append([{k:v for k,v in f.items() if k!='source_hashes'} for f in fits])
            requirement.append({k:part.get(k) for k in ('material','lot','conditioning','rotation','planned_layout_rotation')})
            task['geometry_sha256']=digest([f.get('source_hashes') for f in fits])
        task['criteria_sha256']=digest([tid,who,owner,question,requirement])
        if evidence is not None:task['evidence']=evidence
        tasks.append(task)
        if status!='pass':
            rows.append(item(question,key,status,'dfma.'+kind,detail,action,parts=who,owner=owner,
                             issue_id=tid,obligation=tid))
    requested=load_requests(case)
    for req in requested:
        pid=req['part'];k=req['id']
        status,reason=_load_result(req,checks.get(k),parts.get(pid,{}),actual.get(k,{}))
        if req['requirement'].get('kind')=='transmission_torque':
            d=req['requirement']['drive']
            drive=key_by_id(ctx.get('extensions',{}).get('transmissions',{}).get('checks',[])).get(d['id'],{})
            add('load',k,[pid,d['shaft'].split('::')[0]],'operate','SimpleCAE',
                '提交传力面、方向、材料、止退和循环工况，按扭矩复核接触与轮毂承载。','单点力仅用于估算。',
                evidence=dict(request=req,estimate=drive.get('cae_request'),reason=reason))
            continue
        add('load',k,[pid],'operate','SimpleCAE',
            '按相同 ID 补齐受力部件、局部坐标载荷、选面、支承、材料与限值，复核后提交同范围计算回执。',
            '载荷任务 '+reason,status=status,evidence=dict(request=req,result=actual.get(k)))
    if full:
        for k in sorted(checks.keys()-{r['id']for r in requested}):
            verified=actual.get(k,{})
            add('load',k,[checks[k]['part']],'operate','SimpleCAE',
                '检查指定局部静力工况的分析范围、工艺、网格、支承和限值。',
                '只核对原工单所选刚度判据。',status=verified.get('status','unknown'),evidence=verified)
        for k,j in joints.items():
            if not j.get('loaded'):continue
            if any(r['requirement'].get('interface')==k or k in r['requirement'].get('path',[]) for r in requested):continue
            add('load_scope',k,[doc['bindings'][f]for f in j['pair']],'operate','SimpleCAE',
                '由设计方绑定接头与载荷工况，补充受力面、支承与判据。',
                '受力接头缺少明确的工况映射。')
    specs=case.get('closure',{}).get('connections',{}).get('specs',{})
    paths=cfg.get('paths',{})
    require(isinstance(paths,dict) and set(paths)<=links.keys(),'unknown link in dfma.paths')
    for k,l in links.items():
        j=joints.get(k,{})
        is_thread=l['kind']=='thread'
        tool=ass.get('tools',{}).get(l.get('bolt'),{})
        if is_thread and j:
            for left,right in [('driver_mm','diameter_mm'),('access_mm','access_mm')]:
                if left not in j or tool.get(right)==j[left]:continue
                add('tool_binding',k+'/'+left,l['parts'],'insert',authority.owner(case),
                    '按选定接头统一工具直径及通道尺寸，变更时重新选择并复核空间。',
                    '工单与概念工具声明不符。',status='blocked' if right in tool else 'unknown',
                    evidence=dict(required=j[left],actual=tool.get(right)))
        if not full:continue
        if l['kind'] in ('thread','snap','glue','adhesive'):
            proof=state.get('connections',{}).get('links',{}).get(k,{})
            add('connection',k,l['parts'],'retain',authority.owner(case),
                '向 closure.connections.specs 提交有效啮合、尺寸区间，或卡扣变形及回弹依据。',
                '复核连接尺寸与保持条件。',status=proof.get('status','unknown'),evidence=proof)
        need={'driver'} if is_thread else set()
        if j.get('service') or l.get('serviceable'):need.add('withdraw')
        declared=specs.get(k,{}).get('paths',[])+paths.get(k,[])
        for path in declared:require(path.get('kind') in ('driver','withdraw'),'unknown access check')
        for kind in sorted(need|{p['kind'] for p in declared}):
            results=[]
            for p in declared:
                if p['kind']!=kind:continue
                try:results.append(_access(case,dict(ctx,stage=stage),l,p,tool))
                except Exception as exc:results.append(dict(status='unknown',missing=str(exc)[:170]))
            status=max((a['status']for a in results),key=STATES.index,default='unknown')
            instruction=('指定锁紧步、工具工作位置包络和从外部到工具位的完整平移路径。'
                if kind=='driver' else '给出解除锁紧后指定零件从工作位置到外部的退出路径，需拆除前件时另建该状态。')
            add(kind,k,l['parts'],'insert',authority.owner(case),instruction,
                '工具尺寸比较与实际路径分开核验。' if kind=='driver' else '维修退出路径仅验证声明的拆出件。',
                status=status,evidence=results)
    if full:
        for k,p in parts.items():
            if p['stock'] or p.get('display_only'):continue
            if ctx.get('profile',{}).get('process','fdm')!='fdm':continue
            orientation=state.get('orientation',{}).get('parts',{}).get(k,{})
            add('orientation',k,[k],'make','SimpleCAM',
                '生成带几何与工艺摘要的候选摆向，在 closure.orientation.parts 复查采用的打印面。',
                '复核当前摆向。',status=orientation.get('current_status','unknown'),
                evidence=dict(proposal=orientation.get('proposal')))
        _measurements(case,ctx,state,add)
        _contacts(case,state,links,joints,add)
        _sweeps(doc,findings,stage,add)
    for row in ctx.get('extensions',{}).get('states',{}).get('checks',[]):
        add('phases',row['id'],[row['part']],'operate','SimpleCAM','按装入、在位、传动、解锁及退出分别查证。',
            '分状态验证，保留未覆盖的配对。',status=row['status'],evidence=row.get('phases'))
    # The concept ledger stays immutable. A current result can discharge an exact obligation only.
    by_id={t['id']:t for t in tasks}
    pending={}
    for token in doc.get('selection',{}).get('pending',[]):
        head,_,term=token.partition('/')
        found=by_id.get('sweep/'+token)
        if term in ('driver_access','tool','release','travel'):
            kind={'release':'withdraw','travel':'contacts'}.get(term,'driver')
            found=by_id.get(kind+'/'+head)
        if term=='load':
            loads=[by_id['load/'+x['id']] for x in requested if x['requirement'].get('interface')==head or head in x['requirement'].get('path',[])]
            found=by_id.get('load_scope/'+head) or (loads[0] if len(loads)==1 else None)
        if not found:
            # Keep a separate, typed work queue. A nearby result is not proof of this assertion.
            members=links.get(head,{}).get('parts') or [doc['bindings'][f] for f in
                         joints.get(head,{}).get('pair',[head]) if f in doc.get('bindings',{})]
            owner,action=authority.owner(case),'提交对应界面和装配状态的尺寸、保留面及可达性证据。'
            if term=='load':owner,action='SimpleCAE','按接头逐工况绑定载荷与支承，核查全部限值。'
            if term=='merged_printable':owner,action='SimpleCAM','复核合件的工艺方向、实际支撑与去除通道。'
            if term.startswith('reserve/'):action='校核保留空间与整机包络，并标注受保护对象。'
            tid='commitment/'+token
            found=dict(id=tid,kind='commitment',target=token,parts=sorted(set(members)),owner=owner,
                      status='unknown',action=action,detail=term,scope_sha256=digest([fingerprint,stage,tid]))
            tasks.append(found)
        pending[token]=dict(task=found['id'],status=found['status'],owner=found['owner'])
    return dict(schema='simplecam.obligations/1',case_sha256=fingerprint,stage=stage,tasks=tasks,
                concept_pending=pending,
                requests=[v for v in tasks if v['status']!='pass'],findings=rows,
                status=max((v['status']for v in tasks),key=STATES.index,default='unknown'),
                physical_release=False)


def _measurements(case,ctx,state,add):
    gauge=ctx.get('gauging',{})
    exact=gauge.get('mode')=='matched_lot' and not gauge.get('warnings')
    for f in case.get('fits',[]):
        for k in sorted(set(f['parts'])):
            if ctx['parts'][k]['stock']:continue
            scope=[x for x in gauge.get('targets',[]) if x['part']==k and x['fit']==f['id']]
            observations=[x for x in state.get('calibration',{}).get('targets',[]) if
                          x['part']==k and x['scope']['feature']==f['id'] and 'observed_bound_mm' in x]
            # Generic observation records are informative until bound to the exact fit.
            add('calibration',f['id']+'/'+k,[k],'fit','SimpleCAM',
                '按零件、接口、名义尺寸和打印方向绑定同批量规或首件，情景试算保留复测。',
                '配合实测覆盖范围。',status='pass' if scope and exact else 'warning' if scope or observations else 'unknown',
                evidence=dict(mode=gauge.get('mode'),targets=scope,observations=observations))


def _contacts(case,state,links,joints,add):
    motions=state.get('travel',{}).get('motions',[])
    rows=state.get('contacts',{}).get('pairs',[])
    covered=set()
    for k,l in links.items():
        if not (l.get('relative_motion') or joints.get(k,{}).get('moving')):continue
        pair=set(l['parts'])
        hits=[(m['id'],q) for m in motions for q in m['pairs']if len(pair.intersection(q['members']))>=2]
        missing=[];proof=[]
        for mid,q in hits:
            if q['classification'] in ('bounded','rigid_interface'):continue
            covered.add((mid,tuple(sorted(q['parts']))))
            found=[x for x in rows if x['motion']==mid and set(x['parts'])==set(q['parts'])]
            if not found:missing.append([mid,q['parts']])
            proof.extend(found)
        values=[x['disposition']for x in proof]
        if not hits or missing:values.append('unknown')
        add('contacts',k,pair,'operate','SimpleCAM',
            '声明必需行程并复算，余量不足的配对由 closure.contacts 绑定局部见证面及允许区间。',
            '逐运动、逐端口核对接触。',status=max(values,key=STATES.index,default='pass'),
            evidence=dict(travel_pairs=len(hits),unmapped=missing,contacts=[x['issue_id']for x in proof]))


    # Historical files may lack a link even though the travel stage found a moving pair.
    for m in motions:
        for q in m['pairs']:
            if q['classification'] in ('bounded','rigid_interface'):continue
            pair=tuple(sorted(q['parts']))
            if (m['id'],pair) in covered:continue
            witness=[x for x in rows if x['motion']==m['id'] and set(x['parts'])==set(pair)]
            add('contacts',m['id']+'/'+','.join(pair),q['members'],'operate','SimpleCAM',
                '绑定运动配对与具体功能面，保留原始行程证据，不得按整件豁免。',
                '运动副待定位或待补证。',status=max((x['disposition']for x in witness),key=STATES.index,default='unknown'),
                evidence=dict(classification=q['classification'],parts=list(pair),contacts=[x['issue_id']for x in witness]))


def _sweeps(doc,findings,stage,add):
    ids=doc.get('bindings',{})
    for pending in doc.get('selection',{}).get('pending',[]):
        fields=pending.split('/')
        if len(fields)!=3 or fields[0]!='sweep' or not all(k in ids for k in fields[1:]):continue
        a,b=map(ids.get,fields[1:])
        matched=[x for x in findings if x['code']=='path.sweep' and x['status']=='pass'
                 and a in x['parts'] and b in x['checked'] and b not in x['parts']]
        add('sweep',pending,[a,b],'insert','SimpleCAM','按工单顺序核对装入路径与在位件。',
            '对应构型的平移扫掠。',status='pass' if stage=='check' and matched else 'unknown',
            evidence=[x['target'] for x in matched])
