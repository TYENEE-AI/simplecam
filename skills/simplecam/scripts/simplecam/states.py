"""State-specific contact and service replay, with no pair-wide exemption."""
from . import assembly,contacts
from .common import STATES,digest,key_by_id,item,number,require
from .geometry import sweep,vec,step_shape


def _stop(ctx,part,spec,drive=None):
    """One translational, planar stop. The first full path must be empty up to contact."""
    import numpy as np
    import build123d as bd
    from .witnesses import support
    fixed=spec['part'];a=spec['moving_mm'];b=spec['fixed_mm']
    low=spec['min_mm'];high=spec['max_mm']
    require(vec(a) and vec(b) and fixed in ctx['parts'] and fixed!=part and
            number(low) and number(high) and 0<=low<=high,'invalid stop pair or range')
    require(ctx['stage']=='check','stop awaits current STEP')
    d=np.subtract(b,a);gap=float(np.linalg.norm(d))
    require(gap>1.e-6,'positive stop gap required')
    normal=d/gap
    if drive:
        require(drive['section']['status']=='pass' and normal@drive['section']['axis']>.999999,
                'outward axial stop not aligned to drive')
        high=min(high,drive['link']['end_float_mm'])
    faces=[]
    for key,point,direction in [(part,a,normal),(fixed,b,-normal)]:
        base=step_shape(ctx['parts'][key],ctx['root'])
        ids=support(key,base,np.asarray(point),{})
        require(len(ids)==1,'stop not on a unique bounded face')
        idx,n=next(iter(ids.items()))
        require(n@direction>.999999 and base.faces()[idx-1].geom_type==bd.GeomType.PLANE,
                'opposed planar stop normals required')
        faces.append(dict(part=key,face_one_based=idx,point_mm=point,sha256=ctx['parts'][key]['sha256']))
    hits=sweep(ctx['parts'],{part:[[0,0,0],d.tolist()]},sorted(set(ctx['parts'])-{part}),ctx['root'])
    state=_worst(h['status']for h in hits) if low-1.e-7<=gap<=high+1.e-7 else 'blocked'
    return dict(status=state,scope='nominal_axial_translation',faces=faces,hits=hits,gap_mm=gap,
                allowed_mm=[low,high],torque_qualified=False,whole_pair_exempt=False)


def _worst(states):
    return max(states,key=STATES.index,default='pass')


def _unknown(exc):
    return dict(status='unknown',reason=str(exc)[:220])


def _stroke(ctx,cache,move,prior,reverse):
    # Run the forward equivalent of the reversed stroke: same continuous
    # relative trajectory, with geometry.sweep's exterior endpoint check.
    paths=move['waypoints_mm']
    info=dict(moving=list(paths),installed=sorted(prior),method=move['method'],
              paths_mm={k:v[::-1] if reverse else v for k,v in paths.items()})
    try:
        require(move['method']!='base','base cannot leave via zero path')
        require(all(v==next(iter(paths.values()))for v in paths.values()),'rigid members expected')
        parts=ctx['parts']
        plan=ctx['stage']!='check'
        if plan:
            parts={k:{a:b for a,b in p.items()if a!='file'}for k,p in parts.items()}
        hits=sweep(parts,paths,sorted(prior),ctx['root'],cache,inserting=True,subassembly=True)
        state=_worst(h['status']for h in hits)
        if state=='pass' and (plan or move['method']=='snap'):state='unknown'
        info.update(status=state,hits=hits)
        if reverse:
            for hit in hits:
                if hit['segment']:
                    hit['segment']=len(paths[hit['parts'][0]])-hit['segment']
                    hit['window']=[1-t for t in reversed(hit['window'])]
                    if (hit.get('witness') or {}).get('t') is not None:
                        hit['witness']['t']=1-hit['witness']['t']
    except Exception as exc:info.update(_unknown(exc))
    return info


def _unlock(case,ctx,active,group):
    from .obligations import _access
    ass=case['assembly'];tools=ass.get('tools',{})
    specs=case.get('closure',{}).get('connections',{}).get('specs',{})
    access=case['dfma'].get('paths',{})
    for link in ass.get('links',[]):
        keys=set(link['parts'])
        if not (keys&group and (keys&active)-group):continue
        kind=link['kind'];k=link['id']
        if kind in ('adhesive','glue') or link.get('serviceable') is False:
            yield dict(link=k,status='blocked',reason='non-removable joint')
        elif kind=='snap':
            yield dict(link=k,status='unknown',reason='unlock deflection and tool route required')
        elif kind=='thread' and link.get('bolt') in active:
            bolt=link['bolt']
            if bolt not in group:
                yield dict(link=k,status='blocked',reason='remove fastener before retained members')
                continue
            try:
                # Recheck the original working end and envelope with the
                # installed members at removal, not at initial tightening.
                routes=[p for p in access.get(k,[])+specs.get(k,{}).get('paths',[]) if p['kind']=='driver']
                require(len(routes)==1,'one driver route per fastener required')
                replay=dict(case,assembly=dict(ass,moves=[dict(ids=sorted(active))]))
                result=_access(replay,ctx,link,dict(routes[0],step=1),tools.get(bolt,{}))
                yield dict(result,link=k,scope='driver_only',counterhold_verified=False)
            except Exception as exc:yield dict(_unknown(exc),link=k)


def _service(case,ctx,spec,cache):
    p=spec['part']
    steps=list(assembly.sequence(case['assembly']['moves'],ctx['parts']))
    lookup={k:(m,prior)for _,bench,m,prior in steps if bench is None for k in m['ids']}
    move,prior=lookup[p]
    require(move['method']!='base','choose moving part')
    groups=spec['remove_first']
    require(isinstance(groups,list),'explicit removal sequence required, use [] for direct withdrawal')
    active=set(ctx['parts']);routes=[];ordered=[];seen=set()
    for group in groups+[move['ids']]:
        ids=[group] if isinstance(group,str) else group
        require(isinstance(ids,list) and ids and len(set(ids))==len(ids) and set(ids)<=active-seen,
                'missing or repeated removal member')
        op,_=lookup[ids[0]]
        require(set(op['ids'])==set(ids),'all and only members of this installation group required')
        ordered.append(op)
        seen.update(ids)
    initial=_stroke(ctx,cache,move,prior,False)
    for op in ordered:
        ids=op['ids']
        tools=list(_unlock(case,ctx,active,set(ids)))
        remaining=active-set(ids)
        route=_stroke(ctx,cache,op,remaining,True)
        route.update(unlock=tools,motion_status=route['status'])
        route['status']=_worst([route['status']]+[t['status']for t in tools])
        routes.append(route)
        if route['status']!='pass':break
        active=remaining
    done=routes and p in routes[-1]['moving']
    withdrawal=routes.pop() if done else dict(status='unknown',reason='prior removal not certified')
    release=dict(status=_worst(r['status']for r in routes),steps=routes,
                 scope='removal geometry and declared driver, excluding thread mechanics and counterhold')
    return dict(insert=initial,release=release,withdraw=withdrawal)


def _motion(case,ctx,p,mid,work,flat,fit):
    data=ctx.get('results',{})
    travel=data['travel'];kin=data['kinematics']
    m=key_by_id(travel['motions'])[mid]
    km=key_by_id(kin['motions'])[mid]
    require(m['input_sha256']==digest(km) and p in m['parts'] and p in km['parts'],'motion not bound to part')
    require(all(not q.get('file') or travel['meshes'][k]['sha256']==q['sha256']
                for k,q in ctx['parts'].items() if not q.get('display_only')),'stale or missing travel geometry')
    rows=[];bound=False
    for pair in m['pairs']:
        if p not in pair['members']:continue
        cls=pair['classification'];keys=set(pair['parts'])
        state='pass' if cls in ('bounded','rigid_interface') else 'blocked' if cls=='nominal_intersection' else 'unknown'
        if cls=='budget_exhausted' and travel.get('assumptions',{}).get('enforce_budget') is True:state='blocked'
        row=dict(pair=pair['parts'],classification=cls,residual_mm=pair['residual_mm'],status=state)
        if flat and keys==set(work.get('pair',[])):
            bound=True
            if cls=='budget_exhausted':
                try:row['local']=contacts.local_flat_witness(case,ctx,travel,kin,m,km,pair,work,flat)
                except Exception as exc:row['unmatched']=str(exc)[:140]
        if fit and keys==set(fit['parts']):bound=True
        rows.append(row)
    pending=not rows or (bool(flat or fit) and not bound)
    return dict(status=_worst([r['status']for r in rows]+(['unknown']if pending else [])),
                motion=mid,pairs=rows,functional_pair_bound=bound)


def _functional(case,ctx,spec):
    p=spec['part'];mid=spec.get('motion')
    cfg=case['dfma'];ext=ctx.get('extensions',{})
    table=key_by_id(case.get('fits',[]))
    fit=table[spec['fit']] if 'fit'in spec else None
    unresolved=dict(status='unknown',reason='missing scoped seating or operating evidence')
    seat=operate=unresolved
    flat=None;work={};x=None
    if 'transmission'in spec:
        from . import transmission
        k=spec['transmission'];link=key_by_id(cfg['transmissions'])[k]
        require(link['hub']==p and mid in (None,link['motion']) and fit is None,'inconsistent transmission')
        mid=link['motion'];flat=table[link['flat_fit']]
        checked=ext.get('transmissions') or transmission.analyze(case,ctx)
        x=key_by_id(checked['checks'])[k]
        require(x['link']==link,'stale transmission')
        section=x.get('section',unresolved)
        seat=dict(status=section['status'],transmission=k,engagement_mm=section.get('worst_overlap_mm'),
                  required_mm=link['min_overlap_mm'],reason=section.get('reason'))
        try:work=contacts.working_flats(case,ctx,x)
        except Exception as exc:work=_unknown(exc)
        operate=dict(status=_worst([work['status'],x['status']]),work_faces=work,
                     transmission=k,drive_status=x['status'],reason=x.get('reason'))
    elif fit:
        require(p in fit['parts'] and mid,'unrelated fit or motion')
        rows=[r for r in ext.get('loaded',{}).get('checks',[]) if (r['fit'],r['motion'])==(fit['id'],mid)]
        if len(rows)==1:seat=dict(status=rows[0]['status'],loaded_check=[fit['id'],mid])
    if mid:
        try:travel=_motion(case,ctx,p,mid,work,flat,fit)
        except Exception as exc:travel=_unknown(exc)
        operate=dict(operate,travel=travel,status=_worst([operate['status']if flat else seat['status'],travel['status']]))
    if 'stop' in spec:
        try:
            require(any(m['ids']==[p] for m in case['assembly']['moves']),'single moving stop member required')
            stop=_stop(ctx,p,spec['stop'],x)
        except Exception as exc:stop=_unknown(exc)
        seat=dict(seat,stop=stop,status=_worst([seat['status'],stop['status']]))
    return dict(seat=seat,operate=operate)


def analyze(case,ctx):
    specs=key_by_id(case['dfma']['states'])
    require(specs and len(specs)<=128,'expected 1..128 state checks')
    links=key_by_id(case['assembly'].get('links',[]))
    cache=({},{});checks=[];findings=[]
    for k,spec in specs.items():
        part=spec.get('part');lid=spec.get('link')
        row=dict(id=k,part=part if isinstance(part,str)else '',link=lid,withdrawal_status='unknown',physical_release=False)
        checks.append(row)
        try:
            require(set(spec)<={'id','link','part','remove_first','transmission','fit','motion','stop'},'unsupported state key')
            require(part in ctx['parts'] and (lid is None or part in links[lid]['parts']),'unrelated part or link')
            if lid and 'transmission'in spec:
                owner=key_by_id(case['dfma']['transmissions'])[spec['transmission']]['shaft'].split('::')[0]
                require(owner in links[lid]['parts'],'transmission not on declared link')
            if lid and 'fit'in spec:
                require(set(key_by_id(case['fits'])[spec['fit']]['parts'])<=set(links[lid]['parts']),
                        'fit not on declared link')
            phases=_service(case,ctx,spec,cache)
            phases.update(_functional(case,ctx,spec))
            row['phases']={phase:phases[phase]for phase in ('insert','seat','operate','release','withdraw')}
            row['withdrawal_status']=_worst(phases[q]['status'] for q in ('release','withdraw'))
            row['status']=_worst(x['status']for x in phases.values())
            for phase,info in row['phases'].items():
                q='insert' if phase in ('release','withdraw','insert') else 'retain' if phase=='seat' else 'operate'
                findings.append(item(q,k,info['status'],'states.'+phase,
                    f"{part} · {phase}。"+str(info.get('reason')or ''),'按实际在位件、功能面和工具包络复核本阶段。短行程不能替代完整退出。',
                    issue_id=k+'/'+phase,parts=[part]))
        except Exception as exc:
            row.update(status='blocked',reason=str(exc)[:200])
            findings.append(item('insert',k,'blocked','states.input',row['reason'],
                '核对零件归属、传动和拆除先后。',parts=[part] if isinstance(part,str)else [],issue_id=k))
    return dict(schema='simplecam.states/1',checks=checks,findings=findings,
                status=_worst(q['status']for q in checks),physical_release=False)
