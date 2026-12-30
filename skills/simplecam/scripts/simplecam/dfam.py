"""A design decision is a proposal for a CAD owner. It is never a printing permit."""
from copy import deepcopy
from .concept import ASSET, cost_keys, solve, extent, dominates
from .common import read, save, item, number, require, key_by_id, digest
from .closure import trusted_report
from .manufacture import rotation as rigid
from .geometry import overlap,ZERO
from .concept import box
from . import domain

from . import authority

def explore(spec,excluded=(),*,_legacy=False):
    from .obligations import validate_loads
    validate_loads(spec)
    require(not _legacy or domain.legacy(spec),'legacy replay cannot bypass new constraints')
    data=solve(spec,legacy=_legacy)
    options=data.pop('options')
    priority=spec.get('priority',['uncertain','support_sites','tools','pieces','joints','edits','height_mm','footprint_mm2'])
    if 'priority' not in spec and domain.active(spec) and not _legacy:
        priority=priority[:-2]+['layer_force_N','section_shortfalls']+priority[-2:]
    keys=cost_keys(spec,_legacy)
    require(type(priority)is list and len(set(priority))==len(priority) and set(priority)<=set(keys),'invalid objective')
    order=priority+[k for k in keys if k not in priority]
    pool=[row for row in options if row['id'] not in excluded]
    pool.sort(key=lambda r:tuple(r['cost'][k] for k in order))
    # Stable lexical order means a later item can never dominate an earlier item.
    front=[];costs=[]
    for r in pool:
        cost=r['cost']
        if cost not in costs:
            if any(dominates(c,cost)for c in costs):continue
            costs.append(cost)
        front.append(r['id'])
    best=front[0] if front else None
    branches=dict(**data,options=pool,excluded=list(excluded),priority=order,front=front,recommended=best,
                  status='proposal' if best else 'search_incomplete' if data['coverage']=='bounded' else 'no_candidate')
    return dict(branches,search_sha256=digest(branches))

def reject_equivalents(spec,history,*,_legacy=False):
    if not history:return []
    pool=key_by_id(solve(spec,legacy=_legacy)['options'])
    old_pool={}
    removed=set()
    for h in history:
        if h['option'] not in pool and not _legacy and not old_pool and domain.legacy(spec):
            old_pool=key_by_id(solve(spec,legacy=True)['options'])
        require((h['option'] in pool or h['option'] in old_pool) and h['option'] not in removed and h['spec_sha256']==digest(spec)
                and h['parent'] and h['causes'] and h['report'],'invalid design lineage')
        affected=set(h['functions'])
        require(affected and affected<=key_by_id(spec['functions']).keys(),'invalid conflict scope')
        edges={j['id']for j in spec['interfaces'] if affected.intersection(j['pair'])}
        def signature(row):
            groups=[g for g in row['groups'] if affected.intersection(g['members'])]
            structural=[g['members']for g in groups]
            choice={k:row['methods'][k] for k in edges}
            route=row['steps'] if 'insert' in h['questions'] else None
            direction=groups if {'make','operate'}.intersection(h['questions']) else None
            sections=[s for s in row.get('domain',{}).get('sections',[]) if s['target'] in affected]
            return (structural,choice,route,direction,sections)
        old=signature(pool.get(h['option']) or old_pool[h['option']])
        removed.update(k for k,r in pool.items() if signature(r)==old)
    return sorted(removed)

def decide(spec,mapping,option=None,*,history=(),reason='',_legacy=False):
    """Binding of functions to product instances is explicit, including merged functions."""
    history=deepcopy(list(history))
    bank=explore(spec,reject_equivalents(spec,history,_legacy=_legacy),_legacy=_legacy)
    select=option or bank['recommended']
    require(select and select in bank['front'],'select a surviving non-dominated option')
    if select!=bank['recommended']:require(reason.strip(),'explain the tradeoff')
    row=key_by_id(bank['options'])[select]
    funcs=key_by_id(spec['functions'])
    require(set(mapping)==set(funcs) and all(isinstance(v,str)and v.strip() for v in mapping.values()),'incomplete mapping')
    require(len(set(mapping.values()))==len(row['groups']) and all(
        len({mapping[k] for k in g['members']})==1 for g in row['groups']),'partition conflicts with selected plan')
    doc=dict(schema='simplecam.decision/1',spec=deepcopy(spec),search_sha256=bank['search_sha256'],
             selection=row,bindings=dict(mapping),history=history,reason=reason or 'lexicographic Pareto choice',
             coverage=bank['coverage'],physical_release=False)
    return dict(doc,decision_sha256=digest(doc))

def verified(doc):
    # Replay issued 1.1 decisions byte-for-byte. All newly searched options use the new domain.
    legacy='domain' not in doc['selection'] and domain.active(doc['spec'])
    require(decide(doc['spec'],doc['bindings'],doc['selection']['id'],history=doc['history'],
                   reason=doc['reason'],_legacy=legacy)==doc,'changed or superseded DfAM decision')
    return doc['selection']

def brief(doc):
    row=doc['selection'];mapping=doc['bindings']
    return dict(split={k:mapping[k] for k in sorted(mapping)},
        pose={mapping[g['members'][0]]:g['up'] for g in row['groups'] if not g['stock']},
        sequence=[dict(part=mapping[s['members'][0]],entry=s['entry']) for s in row['steps']],
        return_if='功能、接缝、装入、清理或工作行程冲突时暂停并返回选型。')

def spatial(case,ctx,doc,fail):
    from .geometry import step_shape,volume,overlap,ZERO
    import build123d as bd
    cells=handoff(doc)['Genovate']['cells_mm']
    for pid,b in cells.items():
        p=ctx['parts'][pid]
        if not p.get('file'):
            fail('geometry',pid,'缺少实际功能区的 STEP。',[pid])
            continue
        s=step_shape(p,ctx['root'])
        bounds=s.bounding_box()
        actual=[list(bounds.min),list(bounds.max)]
        if any(lo<a-1e-4 or hi>z+1e-4 for lo,hi,a,z in zip(*actual,*b)):
            fail('envelope',pid,'实体超出构型预留包络。',[pid])
        for r in doc['spec'].get('reserves',[]):
            if all(k in r.get('allow',[]) for k,x in doc['bindings'].items()if x==pid):continue
            low,high=r['box_mm']
            if overlap(actual,r['box_mm'],ZERO,ZERO):
                keep=bd.Box(*(z-a for a,z in zip(low,high)),align=(bd.Align.MIN,)*3).moved(bd.Location(tuple(low)))
                if volume(keep,s)>1e-7:fail('reserve',pid,'侵入保留空间 '+r['id'],[pid])

def handoff(doc):
    row=verified(doc)
    spec=doc['spec'];ids=doc['bindings'];functions=key_by_id(spec['functions'])
    patterns=read(ASSET)['patterns']
    cells={ids[g['members'][0]]:extent([functions[k]['box_mm'] for k in g['members']]) for g in row['groups']}
    links=[dict(id=j['id'],parts=[ids[k]for k in j['pair']],method=row['methods'][j['id']],
                relative_motion=j['moving'],serviceable=j['service']) for j in spec['interfaces']if row['methods'][j['id']]!='integral']
    actions=[dict(a,**patterns[a['pattern']]) for a in row['actions']]
    moves=[]
    for step in row['steps']:
        pid=ids[step['members'][0]]
        moves.append(dict(ids=[pid],method='rigid' if moves else 'base',waypoints_mm={pid:[step['offset_mm'],[0,0,0]]}))
    seams=[a['id'] for a in links]
    params=spec.get('variables',[])
    package=dict(decision_sha256=doc['decision_sha256'],brief=brief(doc),physical_release=False,
                Genovate=dict(cells_mm=cells,seams=seams,keep=spec.get('preserve',[]),reserves=spec.get('reserves',[])),
                CAD=dict(bindings=ids,groups=row['groups'],interfaces=links,actions=actions,moves=moves,variables=params,**{k:row[k] for k in ("synthesis",) if k in row}),
                SimpleCAE=dict(load_cases=spec.get('loads',[]),loaded_interfaces=[j['id']for j in spec['interfaces']if j.get('loaded')],
                    layer_axes={ids[g['members'][0]]:g['up']for g in row['groups'] if not g['stock']}),
                SimpleCAM=dict(pending=row['pending'],recheck=['STEP','fits','installation','removal','load','slice','first_article']))
    if 'domain' in row:
        d=row['domain']
        package['CAD'].update(variables=d['variables'],sections=d['sections'])
        if spec.get('domain',{}).get('transmissions'):
            package['CAD']['transmissions']=spec['domain']['transmissions']
        package['SimpleCAE'].update(tasks=d['loads'],sections=d['sections'])
        package['Genovate'].update(sections=d['sections'],
            critical_surfaces=[dict(target=t['target'],surface=t['surface'],state=t['state'])
                               for t in d['loads'] if t['surface']])
    if 'process' in row:package['SimpleCAM']['process']=row['process']
    if 'cad_provider' in spec:
        package['CAD']['provider']=authority.canonical(spec['cad_provider'])
    else:
        package['SolidCraft']=package['CAD']  # compatibility for 1.3 concept documents
    return package

def matches(rotation,world,expected):
    # R_print_from_local = R_print_from_assembly * R_assembly_from_local.
    return (len(rotation)==3 and len(world)==4 and all(len(r)==3 for r in rotation) and
        all(len(r)==4 for r in world) and all(number(rotation[i][j]) and abs(rotation[i][j]-
        sum(expected[i][k]*world[k][j]for k in range(3)))<1e-6 for i in range(3)for j in range(3)))

def assess(case,ctx):
    """Applied by plan, preflight and check. Block structural contradictions, retain open evidence."""
    doc=case['dfam'];errors=[]
    def fail(code,at,note,parts=()):
        errors.append(item('make',at,'blocked','dfam.'+code,note,'在原设计分支补齐映射或重新选型。',parts=list(parts)))
    try:
        row=verified(doc)
        if 'synthesis' in row:
            from .synthesis import validate_order
            errors.extend(validate_order(case,row))
        if doc['spec'].get('domain',{}).get('transmissions'):
            links=key_by_id(case.get('dfma',{}).get('transmissions',[]))
            for expected in doc['spec']['domain']['transmissions']:
                actual=links.get(expected['id'],{})
                require(all(actual.get(k)==v for k,v in expected.items()) and
                        actual.get('profile',{}).get('kind','double_flat')=='double_flat',
                        'selected transmission was removed or changed')
                pair=next(d['pair'] for d in row['synthesis']['interfaces'].values()
                          if expected['flat_fit'] in d.get('fit_ids',[]))
                require([actual.get('hub'),actual.get('shaft','').split('::')[0]]==
                        [doc['bindings'][x] for x in pair],'drive endpoints changed')
        ids=doc['bindings'];spec=doc['spec'];parts=ctx['parts']
        require(all(spec[k]==case[k]for k in ('project','intent','machine')),'requirement or device drift')
        require(set(ids.values())<=parts.keys(),'missing owner part')
        require(not any(not p['stock'] and k not in ids.values()for k,p in parts.items()),'unplanned custom part')
        require(all(x in case.get('preserve',[])for x in spec.get('preserve',[])),'missing invariants')
        require(all(case.get('brief',{}).get(k)==v for k,v in brief(doc).items()),'brief no longer matches the adopted design')
        functions=key_by_id(spec['functions'])
        for g in row['groups']:
            pid=ids[g['members'][0]];p=parts[pid]
            require(not p.get('display_only'),'visual placeholder cannot own a function')
            matrix=p['matrix_mm']
            require(len(matrix)==4 and all(len(r)==4 and all(map(number,r))for r in matrix) and
                    matrix[3]==[0,0,0,1] and rigid([r[:3]for r in matrix[:3]]),'invalid placement')
            region=extent([functions[k]['box_mm'] for k in g['members']])
            if 'aabb_mm'in p:
                b=p['aabb_mm'];box(b)
                if any(lo<a-1e-5 or hi>z+1e-5 for lo,hi,a,z in zip(*b,*region)):
                    fail('envelope',pid,'装配代理越出声明域。',[pid])
                if p.get('geometry')=='box':
                    for reserve in spec.get('reserves',[]):
                        if not set(g['members'])<=set(reserve.get('allow',[])) and overlap(b,reserve['box_mm'],ZERO,ZERO):
                            fail('reserve',pid,'实心代理侵入保留区。',[pid])
            if not g['stock']:
                require(rigid(p['rotation']),'invalid print rotation')
                if 'bounds_mm'in p and any(x>y+1e-5 for x,y in zip(p['bounds_mm'],g['bounds_mm'])):
                    fail('envelope',pid,'成形包络超出所选方向预算。',[pid])
            if g['stock']:
                if not p['stock'] or p.get('sha256')!=functions[g['members'][0]]['stock_sha256']:
                    fail('stock',pid,'库存身份变化。',[pid])
            elif p['stock'] or p['material']!=g['material'] or not matches(p['rotation'],p['matrix_mm'],g['rotation']):
                fail('frame',pid,'定制件、材料或成形姿态不符。',[pid])
        ass=case.get('assembly',{})
        links=key_by_id(ass.get('links',[]))
        for j in spec['interfaces']:
            k=j['id'];a,b=[ids[z]for z in j['pair']]
            m=row['methods'][k]
            if m=='integral':continue
            l=links.get(k,{})
            for declaration in (l,case.get('closure',{}).get('connections',{}).get('specs',{}).get(k,{}),
                                case.get('joining',{}).get('interfaces',{}).get(k,{})):
                for field,source in [('relative_motion','moving'),('serviceable','service')]:
                    if declaration.get(field,j[source]) is not j[source]:
                        fail('function',k,'接口功能与维护要求不符。',[a,b])
            if m!='adhesive' and any(q.get('kind') in ('adhesive','glue') and {a,b}<=set(q['parts']) for q in links.values()):
                fail('bond',k,'机械接头两端存在未授权的胶接。',[a,b])
            actual=l.get('kind')
            kind={'seat':'connector','thread':'screw','glue':'adhesive'}.get(actual,actual)
            if not {a,b}<=set(l.get('parts',[])) or m!=kind:fail('interface',k,'接头方法或两端不符。',[a,b])
        lookup={k:(i,m)for i,m in enumerate(ass.get('moves',[]))for k in m['ids']}
        last=-1
        for step in row['steps']:
            pid=ids[step['members'][0]]
            idx,m=lookup.get(pid,(-1,{}))
            if idx<=last:fail('order',pid,'缺少装入动作或先后次序改变。',[pid])
            last=idx
            if step['entry']:
                way=m.get('waypoints_mm',{}).get(pid,[])
                v=step['offset_mm']
                axis=next(i for i,d in enumerate(v) if d)
                if (len(way)<2 or way[-1]!=[0,0,0] or
                     any(len(w)!=3 or not all(map(number,w)) or any(abs(w[i])>1e-7 for i in range(3) if i!=axis) for w in way)
                     or way[0][axis]*v[axis]<=0 or any((a[axis]-b[axis])*v[axis]<0 for a,b in zip(way,way[1:]))):
                    fail('entry',pid,'装入方向与方案不符。',[pid])
        for var in spec.get('variables',[]):
            vals=[p['values_mm'][p['parameter']['index']]for p in case.get('fits',[])if
                  p.get('parameter',{}).get('part')==ids[var['function']] and p['parameter']['name']==var['name']]
            a,b=var['limits_mm']
            if not vals or any(not a<=x<=b for x in vals):fail('parameter',var['name'],'功能参数缺失或越界。',[ids[var['function']]])
        if not errors and ctx.get('stage')=='check':
            try:spatial(case,ctx,doc,fail)
            except Exception as e:fail('geometry','@concept',str(e)[:180])
        if not errors:
            errors.append(item('make','@concept','unknown' if row['pending'] or doc['coverage']=='bounded' else 'pass',
                'dfam.binding','核对功能、分件、方向、接头和动作。','候选只作前置筛查，按功能点复核 CAD、切片和实装。',
                decision=doc['decision_sha256'],pending=row['pending'],coverage=doc['coverage']))
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        fail('binding','@concept',str(exc)[:160])
    return errors

def respond(case,folder,root=None):
    """Reopen a blocked design, never auto-adopt or erase evidence from its parent."""
    r=trusted_report(folder,case)
    doc=case['dfam'];old=verified(doc)
    blockers=[f for f in r['findings'] if f['status']=='blocked']
    edits=r['edits']
    ids=doc['bindings']
    failed={k for f in blockers for k in f.get('parts',[f['target']])}
    unknown=[f for f in r['findings'] if f['status']=='unknown']
    result=dict(parent=doc['decision_sha256'],report=r['report_sha256'],physical_release=False,
                approval_required=True,blockers=blockers,pending=[f['code']for f in unknown])
    if not blockers:return dict(result,action='collect_evidence' if unknown else 'review')
    if any(f['code'].startswith(('dfam.','intent.','device.','evidence.','source.')) for f in blockers):
        return dict(result,action='restore_inputs',owner='Agent')
    from .coordination import route,causal
    if any(case.get('dfma',{}).get(k) for k in ('transmissions','learning')):
        from pathlib import Path
        from . import loop
        decision=loop.plan(case,root or Path(folder).resolve().parent)
        if decision.get('job') and decision['action']=='rebuild':
            return dict(result,action='parameters',owner=authority.owner(case),job=decision['job'])
    repair=route(case,r)
    if repair:return dict(result,**repair)
    if (edits['assignments'] or edits.get('manufacturing')) and all(f['question']in ('fit','make')for f in blockers):
        return dict(result,action='parameters',owner=authority.owner(case),proposal=edits,
                    invalidate=['STEP','fits','paths','loads','slicing','first_article'])
    history=doc['history']+[dict(option=old['id'],report=r['report_sha256'],parent=doc['decision_sha256'],
                                 causes=sorted({f['code'] for f in blockers}))]
    spec=doc['spec']
    affected={k for k,p in ids.items() if not failed or p in failed} or set(ids)
    history[-1].update(spec_sha256=digest(spec),functions=sorted(affected),questions=sorted({f['question']for f in blockers}))
    bank=explore(spec,reject_equivalents(spec,history))
    proposal=None
    for candidate in bank['options']:
        levers=causal(old,candidate,spec,ids,blockers)
        if levers:
            proposal=candidate
            break
    if not proposal:return dict(result,action='revise_concept',owner='Agent',history=history,coverage=bank['coverage'])
    # The host will assign new part IDs; do not carry any geometry receipts across a split.
    touched=set(affected)
    for j in spec['interfaces']:
        if affected.intersection(j['pair']) or old['methods'][j['id']]!=proposal['methods'][j['id']]:touched.update(j['pair'])
    for g in proposal['groups']:
        if g not in old['groups']:touched.update(g['members'])
    return dict(result,action='new_branch',levers=levers,history=history,option=proposal,coverage=bank['coverage'],
        affected_functions=sorted(touched),previous_parts=sorted({ids[k] for k in touched}),
        invalidate=['STEP','dfm','fits','paths','contacts','loads','slicing','first_article'],
        owners={'Genovate':'review seams and silhouette',authority.owner(case):'rebind partition and rebuild',
                'SimpleCAE':'reassess load paths','SimpleCAM':'recheck against parent'})

def register(cmds):
    from pathlib import Path
    for action in ('concept','decide','rethink'):
        p=cmds.add_parser(action)
        p.add_argument('input',type=Path)
        p.add_argument('--out',type=Path,required=True)
        if action=='decide':
            p.add_argument('--bindings',type=Path,required=True)
            p.add_argument('--option')
            p.add_argument('--reason',default='')
            p.add_argument('--branch',type=Path)
        elif action=='rethink':p.add_argument('--review',type=Path,required=True)
    cmds.add_parser('patterns')

def dispatch(a):
    if a.command=='patterns':return read(ASSET)
    src=read(a.input)
    if a.command=='concept':
        result=explore(src)
        summary=dict(count=len(result['options']),preferred=result['recommended'],coverage=result['coverage'])
    elif a.command=='decide':
        branch=read(a.branch)if a.branch else {}
        if branch:
            seal=branch.pop('branch_sha256')
            require(seal==digest(branch) and branch['action']=='new_branch' and branch['spec_sha256']==digest(src),'foreign branch')
        result=decide(src,read(a.bindings),a.option or branch.get('option',{}).get('id'),
                      history=branch.get('history',[]),reason=a.reason or ('reopen after conflict' if branch else ''))
        summary=dict(decision=result['decision_sha256'])
    else:
        result=respond(src,a.review,a.input.resolve().parent)
        result['spec_sha256']=digest(src['dfam']['spec'])
        result['branch_sha256']=digest(result)
        summary=dict(action=result['action'])
    a.out.mkdir(parents=True,exist_ok=False)
    save(a.out/(a.command+'.json'),result)
    if a.command=='decide':save(a.out/'handoff.json',handoff(result))
    return dict(summary,out=str(a.out),physical_release=False)
