"""Apply owner-qualified gauge evidence to declared pairs. Never edit machine-wide tolerances."""
from math import dist
from .common import digest,key_by_id,require,item,sha,number
from .gauges import load,text_id
from .manufacture import rotation

IDENTITY=[[1,0,0],[0,1,0],[0,0,1]]

def print_axes(part,layout):
    """Assembly directions back to part, then to STL and plate (3MF uses row vectors)."""
    placement=part.get('matrix_mm')
    if placement is None:
        require(not part.get('file'),'missing assembly placement')
        assembly=IDENTITY
    else:
        require(len(placement)==4 and placement[3]==[0,0,0,1] and
                all(len(row)==4 and all(map(number,row)) for row in placement),'assembly placement')
        assembly=[row[:3] for row in placement[:3]]
    require(all(rotation(m) for m in (assembly,part['rotation'],layout)),'invalid print transform')
    return [[sum(layout[r][i]*part['rotation'][r][s]*assembly[j][s]
                 for r in range(3)for s in range(3))for j in range(3)]for i in range(3)]

def axis(rot,v):
    out=[sum(i*j for i,j in zip(row,v))for row in rot]
    for i,x in enumerate(out):
        if abs(abs(x)-1)<1e-7 and all(abs(y)<1e-7 for j,y in enumerate(out) if j!=i):
            return 'XYZ'[i]
    raise ValueError('non-principal print axis')

def location(op,idx,table,part,rot,channels):
    """The slot of a slot-and-pin pair does not disqualify the round pin."""
    def plain(q):
        require(q.get('kind') in ('locate','slide','rotate') and not q.get('hold')
                and not q.get('requires_profile'),'unsupported or deferred interface')
    def section(q):
        plain(q)
        require(q['model']=='pair' and len(q['features'])==len(q['parts'])==len(q['values_mm'])==2
                and q['parts'][idx]==part['id'],'wrong member or pitch spans separate components')
        f=q['features'][idx]
        require(f['part']==part['id'] and f['hole'] is (idx==0) and f['axis'] in ('X','Y','Z') and
                number(f['mm']) and f['mm']>0 and f['mm']==q['values_mm'][idx],'feature reference')
        for ch in channels:
            if ch.get('fit')==q['id'] or ch.get('flats')==q['id']:
                require(not ch.get('flats') and (idx or not(ch.get('ends_mm') or ch.get('blind'))),
                        'non-round or blind channel')
        return f,axis(rot,[int(f['axis']==k)for k in 'XYZ'])
    if op['model']=='pair':
        _,z=section(op)
        return z,None
    plain(op)
    require(len(op['uses'])==len(set(op['uses']))==2,'expected two pitch endpoints')
    (a,za),(b,zb)=[section(table[k])for k in op['uses']]
    u,v=a['center'],b['center']
    require(len(u)==len(v)==3 and all(number(d) for d in (*u,*v)),'invalid pitch centres')
    length=dist(u,v)
    require(za==zb and a['mm']==b['mm']==op['values_mm'][idx] and
            length>0 and abs(length-op['pitch_mm'])<1e-6,'invalid pitch or diameter')
    z=axis(rot,[(x-y)/length for x,y in zip(u,v)])
    require(z!=za,'pitch must be perpendicular to the feature axes')
    return z,(za,a['mm'])

def matching(record,kind,nom,z,end):
    """A distance between two holes is specific to both hole diameters and axes."""
    table=key_by_id(record['bands'])
    bands=[b for b in table.values() if b['axis']==z and b['kind']==kind and b['nominal_mm']==nom]
    if end:
        def corresponds(b):
            a,c=[table[key] for key in b['ends']]
            return a['id']!=c['id'] and a['index']!=c['index'] and all(
                x['part']==b['part'] and x['kind']==kind[:-6] and x['direction']==z
                and (x['axis'],x['nominal_mm'])==end for x in (a,c))
        bands=[b for b in bands if corresponds(b)]
        require(bands,'no matching pitch diameter or direction')
    else:
        groups={}
        for b in bands:groups.setdefault((b['part'],b['index']),set()).add(b['direction'])
        require(groups and all(v==set('XYZ')-{z}for v in groups.values()),'missing measurement direction')
    return bands

def resolve(case,root):
    """Host declares eligible interfaces after inspecting process & local geometry.
    A process scenario models a future run with the recorded device, lot and conditioning.
    """
    cfg=case['metrology']
    records=[load(ref,root) for ref in cfg['records']]
    mode=cfg['mode']
    require(mode in ('matched_lot','process_scenario','simulation')and records,'unknown evidence mode')
    owner=cfg.get('owner')
    require(not cfg['targets'] or text_id(owner),'owner authorization required')
    base=digest({k:v for k,v in case.items() if k!='metrology'})
    scope=records[0]['scope'];m=case['machine']
    require(len({r['run_id']for r in records})==len(records) and all(
        (r['origin']=='simulation')==(mode=='simulation') and r['scope']==scope and
        r['kit_sha256']==records[0]['kit_sha256'] for r in records),'mixed runs or measurement scopes')
    require(cfg['scope_sha256']==digest(scope)and all(scope[k]==m[k]for k in ('model','nozzle_mm','layer_mm'))
            and scope['process']==m.get('process','fdm'),'machine or process mismatch')
    for k in ('device_id','plate','preset_sha256'):
        if mode=='matched_lot' or m.get(k):require(m.get(k)==scope[k],'machine scope mismatch '+k)
    parts=key_by_id(case['parts']);table=key_by_id(case.get('fits',[]))
    plates=key_by_id(case.get('closure',{}).get('slicing',{}).get('plates',[]))
    baseline=m['tolerances']['printed']
    require(number(baseline)and baseline>=0,'invalid printed tolerance')
    channels=case.get('design',{}).get('channels',[])
    warnings=[dict(run_id=r['run_id'],warning=w)for r in records for w in r['warnings']]
    costs={};items=[];seen=set()
    for link in cfg['targets']:
        k=link['part'];p=parts[k];fid=link['fit'];op=table[fid]
        require(link['eligible'] is True and p['stock'] is False and not p.get('display_only')and not op.get('hold') and
                not op.get('requires_profile')and p['material']==scope['material'],'unqualified fit or material')
        for field in ('lot','conditioning'):
            if mode=='matched_lot'or p.get(field):require(p.get(field)==scope[field],'lot or condition mismatch')
        kind=link['kind'];idx=0 if kind in ('bore','bore_pitch')else 1
        require(kind in ('bore','pin','bore_pitch','pin_pitch')and (fid,idx)not in seen,'duplicate or unknown feature')
        seen.add((fid,idx))
        pitch=kind.endswith('_pitch')
        require(op['model']==('pitch'if pitch else 'pair')and k in op['parts'],'fit model')
        nom=op['pitch_mm'] if pitch else op['values_mm'][idx]
        if p.get('file'):
            require(link.get('case_sha256')==base,'stale owner mapping')
            require(link['step_sha256']==p['sha256']==sha(root/p['file']),'step mismatch')
            plate=plates[link['plate']]
            member=key_by_id(plate['parts'])[k]
            require(plate.get('role','production')=='production' and plate['materials']==[p['material']] and
                    member['source_sha256']==p['sha256'] and member['rotation']==p['rotation'] and
                    plate['preset']['bed_type']==scope['plate'] and digest(plate['preset'])==scope['preset_sha256'],
                    'plate identity or preset changed')
            require(member['stl']['sha256']==link.get('stl_sha256')==sha(root/member['stl']['file'])
                    and plate['input']['sha256']==sha(root/plate['input']['file']),'mesh or source plate changed')
            require(plate['slice']['sha256']==link.get('slice_sha256')==sha(root/plate['slice']['file']),'slice changed')
            layout=member.get('layout_rotation',IDENTITY)
        else:
            require(not any(link.get(v)for v in ('step_sha256','stl_sha256','slice_sha256'))
                    and link.get('profile')=='round' and p['planned_preset_sha256']==scope['preset_sha256']
                    and p['planned_plate']==scope['plate'],'planned process required')
            layout=p.get('planned_layout_rotation',IDENTITY)
        z,end=location(op,idx,table,p,print_axes(p,layout),channels)
        require(link['axis']==z and link['nominal_mm']==nom,'feature nominal or direction changed')
        require(link['preset_sha256']==scope['preset_sha256'],'different target preset')
        bands=[b for r in records for b in matching(r,kind,nom,z,end)]
        bound=max(b['observed_bound_mm']for b in bands)
        extra=max(0.,bound-baseline)
        costs.setdefault(fid,[0.,0.])[idx]=extra
        items.append(dict(fit=fid,part=k,kind=kind,nominal_mm=nom,axis=z,observed_bound_mm=bound,
           original_mm=baseline,applied_mm=max(bound,baseline),additional_mm=extra,
           features=sorted({b['id'] for b in bands})))
    # Each pair uses its own dimensions. A two-pin pitch chain uses the worse
    # mating pair, plus the two independently observed pitch errors if available.
    projection={};per_pair={}
    for fid,op in table.items():
        if op['model']!='pitch':continue
        linked=op.get('uses',[])
        if not (fid in costs or any(k in costs for k in linked)):continue
        require(len(linked)==2,'incomplete pitch association')
        pitch_delta=sum(costs.get(fid,[]))
        projection[fid]=dict(size=max(sum(costs.get(k,[]))for k in linked),pitch=pitch_delta)
        for pair in linked:per_pair[pair]=max(per_pair.get(pair,0.),pitch_delta)
    by_pair={}
    for fid in costs.keys()|per_pair.keys():
        f=table[fid]
        if f['model']!='pair':continue
        pair=tuple(sorted(f['parts']))
        extra=(sum(costs.get(fid,[]))+per_pair.get(fid,0.))/2
        by_pair[pair]=max(by_pair.get(pair,0.),extra)
    return dict(schema='simplecam.applied-gauges/1',mode=mode,scope=scope,records=cfg['records'],
        owner=owner,warnings=warnings,
        scope_sha256=digest(scope),targets=items,costs=costs,chains=projection,
        pairs=[dict(parts=list(k),radial_delta_mm=v)for k,v in sorted(by_pair.items())],
        unqualified='no matched features' if not items else None,physical_release=False)

def attach(case,ctx,findings):
    if 'metrology'not in case:return
    evidence=resolve(case,ctx['root'])
    ctx['gauging']=evidence
    findings.append(item('fit','@gauges','warning'if evidence['targets']else 'unknown','calibration.transfer',
            f"匹配 {len(evidence['targets'])} 个测量目标，模式 {evidence['mode']}。",
            '观测只用于局部风险筛查。复核该批次、原工艺与首件。'))
    if evidence['warnings']:
        findings.append(item('fit','@gauges','warning','calibration.fit_review',
                f"试片记录有 {len(evidence['warnings'])} 项异常，需核对原始读数与试配。",
                '按打印批次复核异常。不得依据试配手感替代零件尺寸或放宽预算。',
                warnings=evidence['warnings']))
