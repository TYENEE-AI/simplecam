"""FDM process choices within an owner-approved concept, never a machine command."""
from functools import lru_cache
import json
from itertools import combinations
import math

from . import rulebase
from .common import STATES,digest,item,key_by_id,number,require

SCENE={'contexts','requirements','records','required','selectors'}
FEATURE={'id','function','feature','axis','values','duty','assembly_mode','failure','joint','methods'}
IDENTITY=('model','process','layer_mm','nozzle_mm','device_id','plate','preset_sha256')
ATTRS=('role','material','lot','conditioning','assembly_mode','duty','support')


def worst(states):
    return max(states,key=STATES.index,default='unknown')


def bind(case,contexts,root,required=()):
    """Snapshot owner rules and reviewed records at the concept boundary, without granting activation."""
    rb=case.get('rulebook',{})
    rulebase.select(case,root)
    return dict(contexts=contexts,requirements=rb.get('requirements',[]),required=list(required),
                records=[rulebase.bound(ref,root) for ref in rb.get('records',[])])


@lru_cache(16)
def _policy(frozen):
    """Cache immutable rule validation only, not placement or candidate decisions."""
    src=json.loads(frozen)
    contexts=key_by_id(src['contexts'])
    require(contexts,'empty process contexts')
    rules=key_by_id(src.get('requirements',[]))
    records={}
    for record in src.get('records',[]):
        state=rulebase.verify(record)
        r=record['rule']
        k=r['id']
        require(k not in records and k not in rules,'duplicate revision or shadowed rule')
        records[k]=dict(state=state,sha256=record['record_sha256'])
        if state=='active':rules[k]=r
    specs={k:rulebase.check(r) for k,r in rules.items()}
    for k,s in src.get('selectors',{}).items():
        require(k in rules and set(s)<={'failure','source','function','up'} and
                all(rulebase.nonempty(v)for v in s.values()),'unsupported process selector')
    require(all('part' not in r['scope'] for r in rules.values()),'select concept rules by function and feature, not part')
    required=src.get('required',[])
    require(isinstance(required,list) and len(set(required))==len(required) and set(required)<=rules.keys(),
            'required rule not available or not active')
    metrics=key_by_id(rulebase.catalog()['metrics'])
    for c in contexts.values():
        require(set(c)<=FEATURE and rulebase.nonempty(c['function']) and
                ('feature' not in c or rulebase.nonempty(c['feature'])) and
                c.get('axis','Z') in ('X','Y','Z'),'invalid process context')
        require(c.get('assembly_mode','separate') in ('in_place','separate'),'invalid assembly mode')
        require(('joint'in c)==('methods'in c) and ('methods'not in c or
                isinstance(c['methods'],list) and c['methods']),'invalid interface filter')
        require(all(k in metrics and number(v) and v>=0 for k,v in c.get('values',{}).items()),
                'invalid process value')
    require(rules,'provide scoped requirements or active records')
    return contexts,rules,specs,records


def concept(spec,row):
    """Apply the same bound rules before Pareto sorting. A match is a declaration only."""
    from .capability import profile
    cfg=spec['process']
    require(set(cfg)<=SCENE,'unknown concept process option')
    contexts,rules,specs,records=_policy(json.dumps(cfg,sort_keys=True,allow_nan=False))
    parts=key_by_id(spec['functions'])
    groups={k:g for g in row['groups'] for k in g['members']}
    machine=profile(spec['machine'])[0]
    checks=[];pending=[];conflicts=[];matched=set()
    for name,c in contexts.items():
        k=c['function']
        p=parts[k];group=groups[k]
        require(not group['stock'],'process context is not a printable function')
        attrs={key:machine.get(key)for key in IDENTITY}
        attrs.update({key:p.get(key)for key in ATTRS})
        attrs.update({a:c[a]for a in ('assembly_mode','duty','feature')if a in c})
        declared=next((a for a in p.get('features',[])if a['id']==c.get('feature')), {})
        axis=c.get('axis',declared.get('axis'))
        require(not declared or axis==declared['axis'],'axis differs from concept')
        if axis and group['up'][1] in 'XYZ':
            attrs['direction']='vertical' if group['up'][1]==axis else 'horizontal'
        for rid,r in rules.items():
            metric=r['metric'];op=specs[rid]['op'];scope=r['scope']
            missing=[a for a in scope if attrs.get(a)is None]
            mismatch=[a for a,v in scope.items()if attrs.get(a) is not None and attrs[a]!=v]
            details=dict(failure=c.get('failure'),source=r['source'],function=k,up=group['up'])
            for key,v in cfg.get('selectors',{}).get(rid,{}).items():
                if details[key] in (None,'??'):missing.append(key)
                elif details[key]!=v:mismatch.append(key)
            if 'joint'in c and row['methods'][c['joint']] not in c['methods']:mismatch.append('joint')
            if metric=='horizontal_bore_mm':
                if 'direction' not in attrs:missing.append('axis')
                elif attrs['direction']!='horizontal':mismatch.append('axis')
            vals=c.get('values',{})
            val=vals.get(metric,vals.get('bore_mm') if metric=='horizontal_bore_mm' else None)
            if mismatch:state='not_applicable'
            elif missing:state='unknown'
            else:
                matched.add(rid)
                state='unknown' if val is None else 'pass' if rulebase.meets(op,val,r['limit']) else r['severity']
            ident=name+'/'+rid
            if state=='blocked':conflicts.append(ident)
            elif state in ('unknown','warning'):pending.append(ident)
            checks.append(dict(context=name,function=k,feature=c.get('feature'),failure=c.get('failure'),
                rule=rid,criteria=digest(r),metric=metric,op=op,limit=r['limit'],unit=r['unit'],value=val,
                source=r['source'],version=r['version'],action=r['action'],owner=specs[rid]['owner'],
                status=state,reason='scope_mismatch' if mismatch else 'missing_context' if missing else
                'missing_value' if val is None else 'declaration',mismatch=mismatch,missing=missing,
                up=group['up'],scope=dict(scope),selectors=cfg.get('selectors',{}).get(rid,{}),
                class_name='active_library' if rid in records else 'owner_requirement',
                direction=attrs.get('direction')))
    pending.extend('rule/'+k for k in cfg.get('required',[]) if k not in matched)
    state='blocked' if conflicts else 'unknown' if pending else 'pass'
    return dict(status=state,checks=checks,pending=pending,conflicts=conflicts,records=records,
                evidence='concept_only',physical_release=False)


def _scene(case):
    """Concept bindings win. With no concept, the engineering job uses instance IDs as function keys."""
    order=case.get('dfma',{}).get('process',{})
    doc=case.get('dfam',{})
    cfg=doc.get('spec',{}).get('process')
    if cfg is not None:
        require(not SCENE.intersection(order),'duplicate concept and job rule inputs')
        return cfg,doc['bindings'],concept(doc['spec'],doc['selection'])
    if not SCENE.intersection(order):return None
    cfg={k:v for k,v in order.items() if k in SCENE}
    groups=[]
    for p in case['parts']:
        up=None
        if not p['stock'] and 'rotation'in p:
            z=p['rotation'][2]
            up=next(('+'+a for a,x in zip('XYZ',z)if abs(x)>1-1.e-7),None)
        groups.append(dict(stock=p['stock'],members=[p['id']],up=up or '??'))
    stub=dict(process=cfg,functions=case['parts'],machine=case['machine'])
    require(all('joint'not in c for c in cfg['contexts']),'interface filter requires a concept')
    return cfg,{p['id']:p['id']for p in case['parts']},concept(stub,dict(groups=groups))


def policy(case):
    data=_scene(case)
    if not data:return [],None
    cfg,mapping,selection=data
    _,rules,_,_=_policy(json.dumps(cfg,sort_keys=True,allow_nan=False))
    bound=[]
    for check in selection['checks']:
        if check['status']=='not_applicable' or check['missing']:continue
        src=rules[check['rule']]
        # Never expand a scoped choice to an unrelated part or an unrelated feature.
        scope=dict(src['scope'],part=mapping[check['function']])
        if check['feature']:scope['feature']=check['feature']
        key='scene.'+digest([check['context'],src['id']])[:20]
        check['bound_id']=key
        bound.append(dict(src,id=key,scope=scope))
    return bound,selection


def _tool(t):
    """Exact axial sweep of a piecewise cylindrical tool including its rotating handle."""
    import build123d as bd
    from .geometry import vec
    require(set(t)=={'role','axis','origin_mm','segments','reach_mm'} and rulebase.nonempty(t['role']),
            'tool identity or fields')
    require(vec(t['axis']) and abs(math.hypot(*t['axis'])-1)<1.e-7 and vec(t['origin_mm']),
            'unit approach axis and seated origin required')
    reach=t['reach_mm']
    require(number(reach) and reach>0,'positive tool approach')
    offset=0
    axis=bd.Vector(t['axis'])
    origin=bd.Vector(t['origin_mm'])
    segments={}
    for name,s in key_by_id(t['segments']).items():
        d,h=s['diameter_mm'],s['length_mm']
        require(set(s)=={'id','diameter_mm','length_mm'} and
                all(number(x) and x>0 for x in (d,h)),'invalid tool envelope')
        pl=bd.Plane(origin=origin+axis*offset,z_dir=axis)
        segments[name]=[bd.Solid.make_cylinder(d/2,h+extra,pl)for extra in (0,reach)]
        offset+=h
    require(segments,'empty tool')
    return segments


def _access(tools,required,solids,stage,margin):
    from .geometry import volume
    from graphlib import TopologicalSorter,CycleError
    require(number(margin) and margin>=0,'non-negative tool clearance')
    require(isinstance(tools,list) and 1<=len(tools)<=8 and all(1<=len(t['segments'])<=12 for t in tools),
            'one to eight tools with up to twelve segments each')
    barrels={t['role']:_tool(t) for t in tools}
    require(len(barrels)==len(tools) and isinstance(required,list) and required and
            all(rulebase.nonempty(k)for k in required),'tool roles')
    pending=['missing/'+role for role in sorted(set(required)-barrels.keys())]
    collisions=[];distances=[];before=TopologicalSorter()
    for t in tools:
        role=t['role'];before.add(role)
        segments=barrels[role]
        if len(segments)<2 or 'handle' not in segments:pending.append('handle/'+role)
        if stage=='plan':continue
        for pid,solid in solids.items():
            # A short probe that begins inside a pocket does not establish access from outside.
            b=solid.bounding_box()
            extent=sum((max(v*a,v*b)-v*x)for v,a,b,x in zip(t['axis'],b.min,b.max,t['origin_mm']))
            if extent>=t['reach_mm']-1.e-6:pending.append('start_plane/'+role+'/'+pid)
            for name,(_,path) in segments.items():
                gap=float(path.distance_to(solid))
                require(number(gap),'tool distance failure')
                rec=dict(role=role,segment=name,obstacle=pid,gap_mm=gap)
                distances.append(rec)
                if gap<=margin+1.e-6:
                    rec['intersection_mm3']=volume(path,solid)
                    collisions.append(rec)
    if stage=='plan':pending.append('CAD')
    # Both tools must fit at once. A crossing of approach sweeps alone can allow staged insertion.
    for a,b in combinations(barrels,2):
        for ka,(sa,pa) in barrels[a].items():
            for kb,(sb,pb) in barrels[b].items():
                if sa.distance_to(sb)<=margin+1.e-6:
                    collisions.append(dict(role=a,segment=ka,obstacle=b,other_segment=kb,
                                           intersection_mm3=volume(sa,sb)))
                if pa.distance_to(sb)<=margin+1.e-6:before.add(b,a)
                if pb.distance_to(sa)<=margin+1.e-6:before.add(a,b)
    try:order=list(before.static_order())
    except CycleError:
        order=None;pending.append('simultaneous_motion_required')
    status='blocked' if collisions else 'unknown' if pending else 'pass'
    return dict(status=status,pending=pending,interferences=collisions,nearest=min(distances,key=lambda d:d['gap_mm'],
                default=None),tested=len(distances),approach_order=order,tools_sha256=digest(tools))


def station(case,ctx,spec,cache):
    from .assembly import sequence
    from .geometry import step_shape
    require(set(spec)<={'id','after','tools','required_roles','clearance_mm','alternatives','prep'},
            'unknown station field')
    events=list(sequence(case['assembly']['moves'],ctx['parts']))
    matches=[(n,i,op,prior)for n,i,op,prior in events if spec['after']in op['ids'] and i==spec.get('prep')]
    require(len(matches)==1,'select one assembled state by member and optional bench step')
    n,i,op,prior=matches[0]
    installed=prior+op['ids']
    solids={}
    if ctx['stage']!='plan':
        for pid in installed:
            if pid not in cache:cache[pid]=step_shape(ctx['parts'][pid],ctx['root'])
            solids[pid]=cache[pid]
    roles=spec.get('required_roles',['driver','counterhold'])
    def inspect(ts):
        return _access(ts,roles,solids,ctx['stage'],spec.get('clearance_mm',0))
    row=inspect(spec['tools'])
    from .proof13 import terminal
    try:row=terminal(case,ctx,spec,solids,n,i,row)
    except Exception as exc:
        # Never downgrade a detected path collision when the terminal proof fails.
        if row['status']!='blocked':raise
        row['terminal_missing']=str(exc)[:180]
    alts=key_by_id(spec.get('alternatives',[]))
    alternatives={}
    for k,v in alts.items():
        try:alternatives[k]=inspect(v['tools'])
        except Exception as exc:alternatives[k]=dict(status='unknown',reason=str(exc)[:160])
    proposal=next((k for k,v in alternatives.items() if v['status']=='pass'),None)
    return dict(id=spec['id'],kind='tools',step=n,prep=i,installed=installed,required_roles=roles,**row,
                alternatives=alternatives,propose=proposal if row['status']!='pass' else None,auto_apply=False)


def access(support,diameter):
    """A free straight probe is necessary for this route but cannot certify peeling."""
    from .deposition import TOL
    if support['reason']=='no_support_paths':return dict(status='pass',state='no_support',samples=[])
    samples=[]
    if diameter:
        require(number(diameter) and diameter>0,'positive probe diameter')
        for s in support['samples']:
            free=s['straight_radius_mm']
            require(set(free)=={sign+k for k in 'XYZ'for sign in '+-'} and
                    all(number(v) and v>=0 for v in free.values()),'six ray distances required')
            samples.append(dict(bed_mm=s['bed_mm'],interface_line=s['interface_line'],roof_line=s['roof_line'],
                            tool_rays=sorted(k for k,v in free.items()if v>diameter/2+TOL),
                            max_diameter_mm=max(0,2*(max(free.values())-TOL))))
    state=('tool_unknown' if not diameter else 'interface_unknown' if not samples else
           'straight_exit_blocked' if any(not s['tool_rays'] for s in samples) else 'grip_and_peel_unknown')
    return dict(status='unknown',state=state,samples=samples,tool_diameter_mm=diameter)


def _peel(row,plate,q,p,ctx):
    """A physical peel observation is valid only for the referenced build, never an entire process."""
    ref=q.get('peel',{}).get(p['id'])
    if not ref:return row
    try:
        doc=rulebase.bound(ref,ctx['root'])
        require(row['state']!='no_support' and doc['schema']=='simplecam.peel/1'
            and doc['part']==p['id'] and doc['step_sha256']==p['sha256']
            and doc['gcode_sha256']==plate['gcode_sha256'] and doc['preset_sha256']==plate['preset_sha256']
            and all(rulebase.nonempty(doc[k])for k in ('actor','build','tool','lot','observation'))
            and p.get('lot',doc['lot'])==doc['lot'] and doc['tool_diameter_mm']==row.get('tool_diameter_mm')
            and number(doc['tool_diameter_mm']) and type(doc['removed_intact']) is bool,'observation scope')
        state='peel_observed' if doc['removed_intact'] else 'peel_failed'
        return dict(row,probe_state=row['state'],state=state,observation_sha256=ref['sha256'],build=doc['build'],
                    status='blocked' if state=='peel_failed' else 'pass' if row['state']=='grip_and_peel_unknown' else 'unknown')
    except Exception as exc:
        return dict(row,status='unknown',probe_state=row['state'],state='invalid_peel',reason=str(exc)[:150])


def _support_rows(case,ctx,cfg):
    from . import deposition
    if ctx['stage']=='plan':return []
    rows=[]
    doc=ctx.get('deposition')
    if not doc and case.get('closure',{}).get('slicing'):
        doc=deposition.analyze(case,ctx)
    plates=case.get('closure',{}).get('slicing',{})
    source=key_by_id(plates.get('plates',[]))
    for plate in (doc or {}).get('plates',[]):
        q=source[plate['id']]
        options=deposition.settings(case,dict(q,preset=q.get('preset',plates.get('preset',{}))))
        for pid in key_by_id(q['parts']):
            p=key_by_id(plate['parts']).get(pid,{})
            if 'support'in p:
                row=access(p['support'],options.get('tool_diameter_mm'))
                row=_peel(row,plate,q,ctx['parts'][pid],ctx)
            else:row=dict(status='unknown',state='missing_plate_readback',samples=[])
            rows.append(dict(id=pid,kind='removal',plate=q['id'],gcode_sha256=plate.get('gcode_sha256'),**row))
    return rows
def _trial(case,ctx,pid,pose,q,base):
    """Only compare one-instance A/Bs. Re-run the original STEP and 3MF/path association per pose."""
    from . import slicing,localcheck,deposition
    p=dict(ctx['parts'][pid],rotation=pose['rotation'])
    trial=dict(ctx,parts={**ctx['parts'],pid:p})
    member,=q['parts']
    require(member['id']==pid and q['role']=='production' and q['materials']==[p['material']],
            'same single printable part and material required')
    preset=q['preset']
    require(preset==base['preset'] and
            member.get('layout_rotation')==base['parts'][0].get('layout_rotation') and
            ctx['profile'].get('preset_sha256') in (None,digest(preset)) and
            p.get('planned_preset_sha256') in (None,digest(preset)) and
            p.get('support') in (None,preset.get('support')),'trial recipe or layout changed')
    record=slicing.inspect(q,trial,preset)
    require(record['status']!='blocked','trial rejected '+str(record['issues'])[:135])
    settings=case['closure'].get('localcheck',{})
    cfg=dict(settings,parts=[pid],feature_scan=True,critical_sections={
        pid:settings.get('critical_sections',{}).get(pid,[])})
    rb=case.get('rulebook',{})
    opts=dict(rb,sections={pid:rb.get('sections',{}).get(pid,[])})
    scene=dict(case,rulebook=opts,closure=dict(case['closure'],localcheck=cfg,slicing=dict(plates=[q])))
    local=localcheck.analyze(scene,trial)
    targets=[t for t in case.get('deposition',{}).get('targets',[])if t['part']==pid]
    scene['deposition']=dict(case.get('deposition',{}),targets=targets)
    trial['results']=dict(slicing=dict(plates=[record]),localcheck=local)
    report=deposition.analyze(scene,trial)
    plate,=report['plates']
    require(plate['parts'],plate.get('reason','trial coverage'))
    part,=plate['parts']
    require('support'in part,'no local STEP match')
    path,=record['paths']
    support=access(part['support'],plate['limits'].get('tool_diameter_mm'))
    require(bool(path['support_layers'])==(support['state']!='no_support'),'support path identity')
    support=_peel(support,plate,q,p,ctx)
    summary=report['summary']
    flow=part['connectivity']
    blockers=[]
    if p.get('support_removable') is False and path['support_layers']:blockers.append('protected_surface')
    if pose['status']=='blocked':blockers.extend(pose['reasons'])
    pending=sorted({f['code']for f in local['findings']+report['findings']if f['status']!='pass'}|
                   {f['code']for f in record['issues']if f['code']!='trial'})
    states=[pose['status'],local['status'],report['status'],record['status'],support['status']]
    return dict(id=pose['id'],status='blocked' if blockers else worst(states),rotation=pose['rotation'],
        blockers=blockers,pending=pending,source_sha256=part['step_sha256'],gcode_sha256=plate['gcode_sha256'],
        scope_sha256=record['scope_sha256'],preset_sha256=plate['preset_sha256'],summary=summary,
        orientation=pose,tool=support,connectivity=flow,support_layers=path['support_layers'],
        mass_g=path['mass_g'],seconds=path['seconds'],support_s=path.get('cli',{}).get('support_s'),
        features=part['features'],bridges=part['bridges'],regions=part['regions'],
        bore_roofs=[b for b in part['features'] if b['kind']=='bore' and b.get('contour_samples')==4],
        locations=[dict(line=v['path']['line'],bed_mm=v['bed_mm'],source_mm=v['surface_mm'],
                   reason=v['reason'])for v in part['bridges'] if v.get('path')])


def _better(v,b):
    from collections import Counter
    if v['status']=='blocked' or v['orientation']['status']=='unknown':return False
    # A conditional comparison may carry common local measurements still to do.
    # No unverified path, support, interface or failed DFM may be traded for shorter printing.
    if any(not k.startswith('dfm.local.') for k in v['pending']):return False
    if not (set(v['pending'])<=set(b['pending']) and
            Counter(v['orientation']['warnings'])<=Counter(b['orientation']['warnings'])):return False
    if v['tool']['state']!='no_support':return False
    # No weighted sum can compensate for a new unresolved or suspended region.
    def costs(x):
        return (x['mass_g'],x['seconds'],x['orientation']['height_mm'],-x['orientation']['bed_mm2'])
    return b['status']=='blocked' or all(a<=z for a,z in zip(costs(v),costs(b))) and (
        b['tool']['state']!='no_support' or costs(v)!=costs(b))


def compare(case,ctx,pid,tools):
    from . import orientation
    result=ctx.get('results',{}).get('orientation',{}).get('parts',{}).get(pid)
    require(result and result.get('checks'),'missing orientation rechecks')
    checks=result['checks']
    source=case.get('process_trials',{}).get(pid,{})
    require(set(source)<=checks.keys(),'trial references an unchecked orientation')
    current=orientation.CURRENT
    trials={}
    for key,pose in checks.items():
        try:
            require(key in source and current in source,'missing paired trial')
            trials[key]=_trial(case,ctx,pid,pose,source[key],source[current])
        except Exception as exc:trials[key]=dict(id=key,status='unknown',reason=str(exc)[:185])
    base=trials[current]
    complete=[v for v in trials.values() if 'gcode_sha256' in v]
    paired='gcode_sha256'in base and len(complete)>=2
    tool_state=worst(v['status']for v in tools)
    ranked=[v for v in complete if paired and v['id']!=current and _better(v,base)]
    choice=min(ranked,key=lambda x:(x['mass_g'],x['seconds'],x['id']),default=None)
    proposal=None
    if choice and tool_state=='pass':
        proposal=dict(id=choice['id'],rotation=choice['rotation'],from_gcode=base['gcode_sha256'],
            status=choice['status'],pending=choice['pending'],mode='owner_review',
            to_gcode=choice['gcode_sha256'],auto_apply=False,
            review=['CAD_owner','critical_faces','fits','loaded_axes','assembly','new_slice'])
    status=worst([base['status'],tool_state,'pass' if paired else 'unknown'])
    return dict(id=pid,kind='comparison',status=status,paired=paired,trials=trials,tools=tool_state,
                better=[v['id'] for v in ranked],proposal=proposal,auto_apply=False)


def analyze(case,ctx):
    """No changes to owner CAD, assembly sequence or machine. Missing evidence stays visible."""
    results=[];findings=[]
    def emit(row):
        k=row['kind'];key=row['id'];status=row['status']
        results.append(row)
        action={'tools':'核对反扭、手柄、起始平面和工具顺序。','removal':'复核工具直径、侧向夹持与剥离。',
                'comparison':'核对同件同工艺、孔顶与锚点，必要时回到分件或换向。',
                'selection':'按同一功能面复测。','input':'补充定向试切、工具或规则。'}[k]
        findings.append(item('insert' if k=='tools' else 'make','@process/'+key,status,'process.'+k,
                        row.get('reason',row.get('state',status)),action,
                        parts=row.get('installed',[key] if k in ('comparison','removal') else []),issue_id=key))
    def unknown(kind,key,reason):
        emit(dict(id=key,kind=kind,status='unknown',reason=str(reason)[:180]))
    try:
        cfg=case['dfma']['process']
        require(isinstance(cfg,dict) and set(cfg)<=SCENE|{'tool_diameter_mm','tools','poses'},'process settings')
        if 'tool_diameter_mm'in cfg:require(number(cfg['tool_diameter_mm'])and cfg['tool_diameter_mm']>0,'positive tool')
        if ctx['profile']['process']=='fdm':
            _,selection=policy(case)
            if selection:
                outputs={r['id']:r for r in ctx.get('rule_decisions',[])}
                for c in selection['checks']:
                    if c['missing'] and c['status']=='unknown':
                        unknown('selection',c['context']+'/'+c['rule'],'缺少范围 '+','.join(c['missing']))
                    if 'bound_id' not in c:continue
                    rec=outputs.get(c['bound_id'],{})
                    emit(dict(id=c['bound_id'],kind='selection',context=c,measurement=rec,
                              status=rec.get('status','unknown')))
            support=_support_rows(case,ctx,cfg)
            for r in support:emit(r)
            if 'tool_diameter_mm'in cfg and not support and not cfg.get('poses'):
                unknown('removal','@plate','没有同向支撑路径。')
        else:unknown('input','machine','只支持 FDM。')
        tools=[];cache={}
        for k,s in key_by_id(cfg.get('tools',[])).items():
            try:v=station(case,ctx,s,cache)
            except Exception as exc:v=dict(id=k,kind='tools',status='unknown',reason=str(exc)[:180])
            emit(v);tools.append(v)
        poses=cfg.get('poses',[])
        require(type(poses)is list and len(poses)==len(set(poses)) and set(poses)<=ctx['parts'].keys(),
                'unique orientation part IDs')
        for pid in poses:
            try:emit(compare(case,ctx,pid,tools))
            except Exception as exc:unknown('comparison',pid,exc)
        if not results:unknown('input','scope','缺少适用场景。')
    except Exception as exc:unknown('input','scope',exc)
    return dict(schema='simplecam.process/1',status=worst(r['status'] for r in results),
                checks=results,findings=findings,physical_release=False,print_authorized=False)
