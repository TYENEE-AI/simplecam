"""CAD-owner handoff. Declare dimensions once, before construction. No CAD or CAE commands here."""
from copy import deepcopy
from pathlib import Path
from .common import digest,read,save,sha,number,require,item,key_by_id,STATES


def reference(path):
    return dict(file=str(Path(path).resolve()),sha256=sha(path))


def checked(ref,root):
    f=Path(root)/ref['file']
    require(f.is_file() and sha(f)==ref['sha256'],'missing or changed evidence '+f.name)
    return f


def draft(case):
    """Current design contract. CAD solids and subsequent observations stay separate."""
    return _draft(case,legacy=False)


def _draft(case,*,legacy):
    """Version 1 is read-only, solely for comparing archived receipts."""
    spec=case.get('design',{})
    if 'cad' in spec:
        from .authority import outputs
        outputs(case)
    parts=key_by_id(case['parts'])
    fits=key_by_id(case.get('fits',[]))
    params={};interfaces=[];open_items=[]
    require(case['intent'] and case['project'] and case['revision'],'design identity')
    require(set(case.get('required_fits',[]))<=fits.keys(),'missing mandatory fit')
    for k in sorted(fits):
        op=fits[k]
        require(op['parts'] and set(op['parts'])<=parts.keys(),'fit ownership')
        f={i:deepcopy(v)for i,v in op.items()if i!='source_hashes'}
        require(f.get('kind') and f.get('model'),'declare interface type and measurement model')
        for x in ('min_mm','max_mm'):
            if op.get(x) is None:open_items.append(dict(fit=k,missing=x,owner='design'))
            else:require(number(op[x]),'nonfinite functional limit')
        if number(op.get('min_mm')) and number(op.get('max_mm')):
            require(op['min_mm']<=op['max_mm'],'inverted functional limits')
        param=op.get('parameter')
        if param:
            owner=param['part'];index=param['index']
            require(owner==op['parts'][0] and not parts[owner]['stock'] and index==0,'locked dimension')
            current=op['values_mm'][index]
            lo,hi=param['limits_mm']
            require(all(map(number,(lo,current,hi))) and lo<=current<=hi,'out of range CAD parameter')
            value=dict(part=owner,name=param['name'],value_mm=current,range_mm=[lo,hi])
            pid=(owner,param['name'])
            require(param['name'] and params.setdefault(pid,value)==value,'conflicting driving dimension')
        interfaces.append(f)
    a=case.get('assembly',{})
    kin=case.get('codesign',{}).get('kinematics',{})
    cae=case.get('codesign',{}).get('coupling',{})
    movements=key_by_id(kin.get('motions',[]))
    channels=key_by_id(spec.get('channels',[]))
    used=set()
    for channel in channels.values():
        mid=channel['motion']
        require(mid in movements and channel.get('source') and channel.get('phase')=='operate',
                'channel requires motion, phase and design source')
        for fid in [channel['fit']]+([channel['flats']]if channel.get('flats')else []):
            require(fid in fits and (mid,fid)not in used,'missing or repeated channel fit')
            used.add((mid,fid))
            require(fits[fid]['model']=='pair' and fits[fid]['kind'] in ('locate','rotate','slide'),
                    'a clearance channel cannot authorize preload, threads or bonding')
    instances=[]
    for k,p in sorted(parts.items()):
        require(isinstance(p['stock'],bool),'inventory identity required')
        spec_part={t:p.get(t)for t in ('id','stock','role','sku','motion','material','lot','matrix_mm',
            'rotation','display_only','temp_c','wall_mm','floor_mm','support_removable','first_article')}
        if p['stock']:
            require(p.get('sha256'),'stock must be pinned before CAD')
            spec_part['stock_sha256']=p['sha256']
        instances.append(spec_part)
    doc=dict(schema='simplecam.design/1',project=case['project'],revision=case['revision'],units='mm',
        frame='assembly',intent=case['intent'],concept=case.get('brief'),preserve=case.get('preserve',[]),
        machine=case['machine'],instances=instances,parameters=list(params.values()),interfaces=interfaces,
        required_fits=case.get('required_fits',[]),assembly={k:a.get(k)for k in
            ('moves','links','precedes','tools','required_motions','snap_parts')},kinematics=kin,
        load_cases=[{i:v for i,v in c.items() if i!='evidence'}for c in cae.get('checks',[])],
        analysis_settings_sha256=digest({k:v for k,v in cae.items()if k!='checks'}),
        travel=case.get('codesign',{}).get('travel'),repair=case.get('closure',{}).get('repair'),
        constraints={k:case.get('closure',{}).get(k) for k in ('connections','contacts','localcheck','calibration','orientation')},
        planning=case.get('codesign',{}).get('planning'),probe_fits=case.get('probe_fits'),
        intent_source=spec,open_items=open_items)
    extensions={k:case[k]for k in ('joining','deposition','rulebook','process_tests')if k in case}
    fields=('manufacturing','bed_c','assembly_mode','duty','support','planned_plate',
            'planned_preset_sha256','conditioning','process_scope_sha256')
    feature_inputs={k:{field:p[field]for field in fields if field in p}
                    for k,p in parts.items()if set(fields).intersection(p)}
    if extensions or feature_inputs:
        from .rulebase import catalog
        doc['manufacturing']=dict(options=extensions,features=feature_inputs,catalog_sha256=digest(catalog()))
    if not legacy:
        doc['schema']='simplecam.design/2'
        if 'dfma' in case:
            from .coordination import graph
            from .obligations import load_requests
            doc.update(dfma=case['dfma'],feature_graph=graph(case),load_requests=load_requests(case))
        for spec_part in instances:
            p=parts[spec_part['id']]
            spec_part.update({k:p[k] for k in ('bounds_mm','aabb_mm','geometry','requires_tool',
                              'planned_layout_rotation') if k in p})
        doc['assembly'].update({k:a[k] for k in ('supplied','motions') if k in a})
        for key in ('dfam','issues','motion_hash','lineage','drive_trials'):
            if key in case:doc[key]=case[key]
    return deepcopy(dict(doc,design_sha256=digest(doc)))


def snapshot(case,root):
    refs={}
    for p in case['parts']:
        checked(p,root)
        refs[p['id']]=p['sha256']
    for op in case.get('fits',[]):
        require(op.get('source_hashes')=={k:refs[k]for k in op['parts']},'unbound interface '+op['id'])
    return refs


def publish(case,work_order,folder,root,native=None,mode='generated'):
    """Manual owner handoff. Do not claim that a post-export check ran before CAD."""
    require(not (Path(folder)/'cad.intent.json').exists(),'publish into a new revision')
    require(read(work_order)==draft(case),'owner changed specification during CAD build')
    screen=preflight(case,root)
    save(Path(folder)/'preflight.json',screen)
    return _publish(case,work_order,folder,root,native,mode,screen,'at_publication')


def _screen(screen,design_sha256):
    require(screen.get('schema')=='simplecam.preflight/1' and screen.get('physical_release') is False
            and screen['design_sha256']==design_sha256,'stale preflight')
    require(not any(row['status']=='blocked' for row in screen['findings']),'resolve design preflight before export')


def _publish(case,work_order,folder,root,native,mode,screen,phase='before_export'):
    """Commit sidecars only after owner export. Interrupted builds leave no valid case marker."""
    folder=Path(folder);root=Path(root)
    require(mode in ('generated','reimport'),'CAD publication mode')
    approved=read(work_order)
    require(approved==draft(case),'owner changed specification during CAD build')
    _screen(screen,approved['design_sha256'])
    saved=folder/'preflight.json'
    require(digest(read(saved))==digest(screen),'owner changed preflight during CAD build')
    for ref in screen.get('gauging',{}).get('records',[]):checked(ref,root)
    for ref in approved['intent_source'].get('sources',[]):checked(ref,root)
    ids=snapshot(case,root)
    native=native or {}
    if 'cad' in approved['intent_source']:
        require(set(native)<=set(approved['intent_source']['cad']['editable_parts']), 'CAD edit not authorized')
    require(set(native)<=ids.keys() and (native or mode=='reimport'),'missing owner build record')
    require(set(approved['intent_source'].get('pending_rebuild',[]))<=native.keys(),'missing requested rebuild')
    for k,ref in native.items():
        p=key_by_id(case['parts'])[k]
        require(not p['stock'],'cannot rebuild stock')
        from .geometry import step_shape
        require(step_shape(p,root).solids(),'missing CAD solid')
        require(checked(ref,root).stat().st_size>0 and ref['sha256']!=ids[k],'missing distinct native record')
    receipt=dict(schema='simplecam.export/2',work_order=reference(work_order),mode=mode,
                 preflight=reference(saved),phase=phase,native=native,steps=ids,
                 design_sha256=approved['design_sha256'])
    out=folder/'cad.intent.json'
    save(out,dict(receipt,receipt_sha256=digest(receipt)))
    cfg=case.setdefault('closure',{}).setdefault('intent',{})
    cfg.update(receipt=reference(out),design_sha256=approved['design_sha256'])
    # An approved proxy-level mapping does not authorize reuse on a new STEP or slice.
    if 'metrology' in case:
        case.pop('metrology')
    return case


def preflight(case,root='.',*,previous=None):
    """Run the same in-memory checks as plan, including assembly and external vetoes."""
    from .review import _evaluate
    screen=_evaluate(case,root,previous=previous)
    return dict(screen,design_sha256=draft(case)['design_sha256'])


def depth_edit(spec,guard_mm):
    """Smallest allowed common depth change for aligned blind seats, never authorizes merging."""
    from math import floor
    pitch=spec['increment_mm'];limit=spec['max_remove_mm'];reserve=spec['reserve_mm']
    require(spec['name'] and spec['seats'] and all(number(x)and x>=0 for x in
            (pitch,limit,reserve,guard_mm)) and pitch>0 and limit/pitch<=10000,'owner depth grid')
    seats=key_by_id(spec['seats'])
    for seat in seats.values():
        require(all(number(seat[k]) for k in ('depth_mm','tip_mm','back_mm','min_web_mm')) and
                seat['back_mm']>seat['depth_mm']>0 and seat['tip_mm']>0 and seat['min_web_mm']>0,
                'invalid seat datum')
    for i in range(floor(limit/pitch+1e-10)+1):
        change=round(i*pitch,10)
        if change>limit:break
        values={}
        for k,s in seats.items():
            d=s['depth_mm']+change
            end=round(d-s['tip_mm'],10);web=round(s['back_mm']-d,10)
            if end<=guard_mm+reserve+1e-9 or web<s['min_web_mm']:break
            values[k]=dict(depth_mm=round(d,10),end_gap_mm=end,web_mm=web)
        else:
            return dict(status='proposed' if i else 'unchanged',name=spec['name'],delta_mm=change,
                values=values,guard_mm=guard_mm,limits_sha256=digest(spec),physical_release=False)
    return dict(status='no_feasible_depth',name=spec['name'],physical_release=False)


def propose_dimensions(case,root='.',*,previous=None):
    """Only unambiguous, scoped owner parameters may enter the detached alternative."""
    out=deepcopy(case)
    assessment=preflight(out,root,previous=previous)
    require(not any(f['code']=='rule.shared_parameter'for f in assessment['findings']),'shared CAD parameter')
    plan=assessment['edits']
    automatic=[e for e in plan['manufacturing']if 'proposed'in e and 'name'in e]
    edits=plan['assignments']+automatic
    require(edits,'no bounded change available')
    fits=key_by_id(out.get('fits',[]))
    names=[(e['part'],e['name']) for e in edits]
    require(len(names)==len(set(names)),'intersect shared parameters in the owner model first')
    for change in automatic:
        part=key_by_id(out['parts'])[change['part']]
        field=key_by_id(part['manufacturing'])[change['feature']]
        metric=field['metric']
        require(not part['stock'] and field['value']==change['old'] and
                change['case_sha256']==digest(case),'stale or locked feature')
        require(not any(op.get('parameter',{}).get('part')==part['id'] and
                op['parameter']['name']==change['name']for op in fits.values()),'shared fit parameter')
        if metric in part:
            require(part[metric]==change['old'],'conflicting owner values')
            part[metric]=change['proposed']
        field['value']=change['proposed']
    for change in plan['assignments']:
        for fid in change['interfaces']:
            fit=fits[fid]
            require(fit['model']=='pair' and fit['values_mm'][0]==change['old_mm'],'unsupported dependent dimension')
            fit['values_mm'][0]=change['new_mm']
            if fit.get('features'):
                head=fit['features'][0]
                require(head['part']==change['part'] and head['mm']==change['old_mm'],'feature mismatch')
                head['mm']=change['new_mm']
    out['revision']+='-'+digest(edits)[:10]
    design=out.setdefault('design',{})
    design['pending_rebuild']=sorted(set(design.get('pending_rebuild',[]))|{e['part']for e in edits})
    require(not any(r['status']=='blocked' for r in preflight(out,root,previous=previous)['findings']),'revised constraints still blocked')
    return out


def _relocate(c,root):
    # Only local references are moved into the new revision. Never edit the input case.
    def relocate(x):
        if isinstance(x,dict):
            if isinstance(x.get('file'),str)and not Path(x['file']).is_absolute():
                x['file']=str((Path(root)/x['file']).resolve())
            for v in x.values():relocate(v)
        if isinstance(x,list):
            for v in x:relocate(v)
    relocate(c)
    proc=c.get('process_tests',{})
    if proc.get('library'):proc['library']=str((Path(root)/proc['library']).resolve())


def build(case,destination,exporter,root='.',*,mode='generated',previous=None,plan=None):
    """Trusted host calls exporter(order, directory) -> {id:{step:ref,native:ref}}.
    Preserve the input. Case-relative unchanged references are resolved from root.
    """
    folder=Path(destination).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    c=deepcopy(case)
    _relocate(c,root)
    order=draft(c)
    path=folder/'design.intent.json'
    save(path,order)
    parts=key_by_id(c['parts'])
    screen=preflight(c,root,previous=previous)
    if plan is not None:
        expected=read(plan)
        seal=expected.pop('report_sha256')
        require(seal==digest(expected) and expected['schema']=='simplecam.report/1' and
                expected['stage']=='plan' and expected['case_sha256']==digest(case) and
                expected['profile_sha256']==screen['profile_sha256'] and
                expected['changes'].get('previous_sha256')==screen['changes'].get('previous_sha256'),
                'stale planning report or different revision baseline')
        require(not any(f['status']=='blocked' for f in expected['findings']),'resolve plan before export')
        screen.update(plan_sha256=seal,plan_case_sha256=expected['case_sha256'])
    save(folder/'preflight.json',screen)
    _screen(screen,order['design_sha256'])
    for ref in order['intent_source'].get('sources',[]):checked(ref,root)
    for p in parts.values():
        if p['stock']:
            require(p.get('file'),'inventory source required before CAD')
            checked(p,root)
    must=set(order['intent_source'].get('pending_rebuild',[]))
    records=exporter(deepcopy(order),folder)
    require(read(path)==order and isinstance(records,dict),'work order changed or exporter failed')
    require(must<=records.keys(),'missing revised CAD output')
    if 'cad' in c.get('design',{}):
        from .authority import outputs
        require(records.keys()==outputs(c),'unexpected or missing CAD output')
    native={}
    for k,rec in records.items():
        p=parts[k]
        require(not p['stock'],'stock is read-only')
        ref=rec['step']
        src=checked(ref,folder)
        require(src.suffix.lower()in ('.step','.stp') and src.resolve().is_relative_to(folder),'export to a new STEP')
        require(src.stat().st_size and (k not in must or ref['sha256']!=p.get('sha256')),'empty or unchanged revision')
        if ref['sha256']!=p.get('sha256'):
            # The ordered envelope remains a stated design constraint, never a measurement.
            p.pop('dfm',None)
        p.update(file=str(src.resolve()),sha256=ref['sha256'])
        source=checked(rec['native'],folder).resolve()
        require(source.is_relative_to(folder),'new native record required')
        if 'cad' in c.get('design',{}):
            require(source!=src.resolve() and source.stat().st_size and sha(source)!=ref['sha256'],
                    'editable native file required separately from STEP')
        native[k]=reference(source)
    for op in c.get('fits',[]):
        op['source_hashes']={k:parts[k]['sha256'] for k in op['parts']}
    _publish(c,path,folder,folder,native,mode,screen)
    save(folder/'case.json',c)
    return c


def verify(case,root):
    cfg=case['closure']['intent']
    rec=read(checked(cfg['receipt'],root))
    seal=rec.pop('receipt_sha256')
    require(digest(rec)==seal,'CAD receipt hash')
    plan=read(checked(rec['work_order'],root))
    legacy=rec['schema']=='simplecam.export/1'
    if legacy:
        require('dfma' not in case and 'dfam' not in case and 'design_sha256' not in cfg and 'preflight' not in rec
                and 'phase' not in rec,'legacy receipt cannot cover a new work order')
    else:
        require(rec['schema']=='simplecam.export/2' and cfg.get('design_sha256')==rec['design_sha256']
                and rec['phase'] in ('before_export','at_publication'),'CAD receipt version')
        screen=read(checked(rec['preflight'],root))
        _screen(screen,rec['design_sha256'])
        for ref in screen.get('gauging',{}).get('records',[]):checked(ref,root)
    require(plan==_draft(case,legacy=legacy) and plan['design_sha256']==rec['design_sha256'],'stale design intent')
    require(snapshot(case,root)==rec['steps'],'model version mismatch')
    require(rec['mode'] in ('generated','reimport') and (rec['mode']=='reimport' or rec['native']),'export mode')
    if 'cad' in plan['intent_source']:
        require(set(rec['native'])<=set(plan['intent_source']['cad']['editable_parts']), 'CAD edit not authorized')
    require(set(rec['native'])<={p['id'] for p in case['parts'] if not p['stock']},'native ownership')
    require(set(plan['intent_source'].get('pending_rebuild',[]))<=rec['native'].keys(),'missing native revision')
    require(all(ref['sha256']!=rec['steps'][k] for k,ref in rec['native'].items()),'native identity')
    for ref in [*rec['native'].values(),*plan['intent_source'].get('sources',[])]:checked(ref,root)
    return plan,rec


def analyze(case,ctx):
    try:
        plan,rec=verify(case,ctx['root'])
    except Exception as e:
        fail=item('fit','@intent','blocked','intent.stale',str(e)[:200],'回设计端核对参数、源几何、原始约束和当前版次。')
        return dict(status='blocked',findings=[fail],channels=[],verified=False)
    from .channels import audit
    rows,groups=audit(case,ctx,plan)
    # A STEP hash says nothing about the regenerated dimensions. Re-measure
    # dependent pair and chain features, even when historical probe_fits was off.
    from .sections import probe
    measured={r['target'] for r in rows if r['code']=='fit.section'}
    # A partial export must not silently drop prior witnesses for unchanged neighbours.
    previous=(ctx.get('previous') or {}).get('findings',[])
    repeat={f['target'] for f in previous if f['code']=='fit.section'} if not case.get('probe_fits') else set()
    affected=[op for op in case.get('fits',[]) if op['id'] not in measured and
              (op['id'] in repeat or set(rec['native']).intersection(op['parts']))]
    rows.extend(probe(dict(fits=affected),ctx))
    decisions=[]
    for m in ctx.get('travel',{}).get('motions',[]):
        for old in m['pairs']:
            if old['classification']!='budget_exhausted':continue
            matches=[x for x in groups if x['motion']==m['id'] and set(x['parts'])==set(old['parts'])]
            valid=len(matches)==1 and matches[0].get('status')=='bounded' and matches[0]['lower_mm']>0
            partner=matches[0] if len(matches)==1 else {}
            decisions.append(dict(id=digest([m['id'],sorted(old['parts']),'operate']),motion=m['id'],
                parts=old['parts'],original_mm=old['residual_mm'],
                clearance='conditional_bound' if valid else 'unresolved',
                functional_limits_complete=bool(valid and partner['functional_limits_complete']),
                reason=partner.get('reason') or ('profile verified' if valid else 'no unique declared clearance channel'),
                radial_lower_mm=partner.get('radial_lower_mm'),physical_release=False))
    if 'preflight' in rec:
        detail='已比对设计输入、几何代理、外部约束、预检及 CAD 回执。'
        prior=read(checked(rec['preflight'],ctx['root'])).get('gauging',{})
        if prior.get('targets'):
            current=ctx.get('gauging',{})
            if (current.get('scope_sha256')!=prior['scope_sha256'] or
                    any(t not in current.get('targets',[]) for t in prior['targets'])):
                rows.append(item('fit','@gauges','unknown','calibration.rebind',
                    '工单使用了概念期量测。新几何与盘未复现同一组测量依据。',
                    '复核同批、工艺、轴向和截面，为成品重新绑定或另发工单。',
                    planned=prior['targets'],scope_sha256=prior['scope_sha256']))
    else:
        detail='旧版工单已核对原有接口、设计输入和几何。未绑定代理、外部阻断或前置量测。'
    rows.insert(0,item('fit','@intent','pass','intent.bound',detail,'保留设计端原始版本。'))
    return dict(schema='simplecam.intent-review/1',verified=True,design_sha256=plan['design_sha256'],
        mode=rec['mode'],preflight_phase=rec.get('phase','legacy_unbound'),status=max((r['status']for r in rows),key=STATES.index),
        findings=rows,channels=groups,decisions=decisions,open_items=plan['open_items'],physical_release=False)
