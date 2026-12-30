"""Check a separate owner-built revision. No CAD macros or executables from case files."""
from pathlib import Path
from copy import deepcopy
from .common import key_by_id,require,save,sha,read,digest,number
from .closure import trusted_report,artifact,propose,history


def geometry_delta(before,after,rule):
    """Bidirectional solid difference in the original local part frame."""
    import build123d as bd
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    def cut(a,b):
        op=BRepAlgoAPI_Cut(a.wrapped,b.wrapped)
        require(op.IsDone() and not op.Shape().IsNull(),'Boolean cut failed')
        diff=bd.Compound(op.Shape())
        require(diff.is_valid,'invalid cut')
        return diff
    low,high=rule['zone_mm']
    require(len(low)==len(high)==3 and all(number(i)and number(j)and j>i for i,j in zip(low,high)),'local edit box')
    box=bd.Solid.make_box(*(j-i for i,j in zip(low,high)),bd.Plane(origin=tuple(low)))
    old,new=map(bd.import_step,(before,after))
    for s in (old,new):require(s.is_valid and len(s.solids())==1 and s.volume>0,'single valid solid required')
    plus,minus=cut(new,old),cut(old,new)
    # Absolute numerical noise, not a process tolerance.
    tol=1e-6
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    def mass(shape):
        props=GProp_GProps()
        BRepGProp.VolumeProperties_s(shape.wrapped,props,1e-10,True)
        return props.Mass()
    added,removed=mass(plus),mass(minus)
    require(abs(mass(new)-mass(old)-added+removed)<tol and min(added,removed)>=0,'unbalanced volume')
    outside=sum(mass(cut(d,box)) for d in (plus,minus)if mass(d)>tol)
    ok={'remove':added<=tol,'add':removed<=tol,'reshape':True}[rule['mode']]
    return dict(added_mm3=added,removed_mm3=removed,outside_mm3=outside,noise_mm3=tol,
                ok=ok and added+removed>tol and outside<=tol)


def replace_plates(config,updates,changed,parts):
    pending=set(updates)
    for plate in config.get('plates',[]):
        by_id=key_by_id(plate.get('parts',[]))
        affected=changed&by_id.keys()
        if not affected:continue
        k=plate['id'];pending.remove(k)
        fresh=updates[k]
        require(set(fresh['stls'])==affected and fresh['input']['sha256']!=plate['input']['sha256'],'plate update incomplete')
        plate['input']=fresh['input']
        for i in affected:
            by_id[i].update(stl=fresh['stls'][i],source_sha256=parts[i]['sha256'])
    require(not pending,'unauthorized plate change')
    for k in ('manifest_sha256','package_sha256'):config.pop(k,None)


def candidate(case,job,delta,work,root,review,log,screen=None):
    from .manufacture import inspect
    require(set(delta)<={'geometry','fits','plates'}|({'native'} if 'design'in case else set()),'edits outside owner contract')
    cur=deepcopy(case)
    from .intent import _relocate
    _relocate(cur,root)
    cur['revision']=case['revision']+'-'+job['request_sha256'][:10]
    log['superseded_artifacts']=cur.pop('artifacts',[])
    config=cur['closure']
    rule=key_by_id(config['repair']['parameters'])[job['parameter']]
    rule['value_mm']=job['next_mm']
    ids=set(job['parts']);parts=key_by_id(cur['parts'])
    require(ids==set(delta['geometry']) and ids,'missing or extra CAD changes')
    log['geometry']={}
    for key in sorted(ids):
        ref=delta['geometry'][key];p=parts[key]
        new=Path(ref['file']).resolve()
        require(not p['stock'] and new.is_relative_to(work) and new.suffix.lower()in ('.step','.stp')
            and ref['sha256']==sha(new) and sha(p['file'])==p['sha256']==job['source_sha256'][key],'wrong geometry identity')
        check=geometry_delta(p['file'],new,rule)
        log['geometry'][key]=check
        require(check['ok'],'geometry outside authorized scope')
        p.update(file=str(new),sha256=sha(new))
        if 'design' not in cur:p.pop('bounds_mm',None)
        p.pop('dfm',None)
        rows,extra=inspect(p,dict(root=work,out=work,profile=review['profile']),True)
        require('dfm'in extra and not any(x['status'] in ('blocked','unknown')for x in rows),'live DFM unsuccessful '+str(rows)[:260])
        p.update(dfm=extra['dfm'])
        if 'design' not in cur:p.update(bounds_mm=extra['bounds_mm'])
    edits=delta.get('fits',{})
    require(set(edits)==set(rule.get('fits',[]))<=key_by_id(cur.get('fits',[])).keys(),'fit list drift')
    for op in cur.get('fits',[]):
        touches=ids&set(op['parts'])
        if op['id']in edits:
            patch=edits[op['id']]
            require(touches and set(patch)=={'features','values_mm'} and cur.get('probe_fits') and
                    len(patch['features'])==len(op['features'])>0 and len(patch['values_mm'])==len(op['values_mm']),'invalid fit update')
            scale=rule['fit_gains'][op['id']]
            require(len(scale)==len(op['values_mm']) and all(number(g) and number(y) and
                    abs(x+g*(job['next_mm']-job['prior_mm'])-y)<1e-7
                    for x,g,y in zip(op['values_mm'],scale,patch['values_mm'])),'unrelated dimension change')
            for a,b in zip(op['features'],patch['features']):
                allowed={'center','mm'} if a['part']in touches else set()
                require(a.keys()==b.keys() and all(a[k]==b[k] for k in a.keys()-allowed),'unauthorized feature change')
            op.update(patch)
        for t in touches:op.setdefault('source_hashes',{})[t]=parts[t]['sha256']
    replace_plates(config.get('slicing',{}),delta.get('plates',{}),ids,parts)
    if 'design' in cur:
        from . import intent
        cur['design']['pending_rebuild']=sorted(ids)
        native=delta['native']
        require(set(native)==ids and all(intent.checked(v,work).resolve().is_relative_to(work)
                for v in native.values()),'expected fresh native geometry')
        intent._publish(cur,work/'design.intent.json',work,work,native,'generated',screen)
    return cur


def validate(prior,after,old,new,job,log):
    require(prior.get('rules',{}).get('active_sha256')==after.get('rules',{}).get('active_sha256'),
            'rule scope changed, establish a comparable baseline')
    require(not after.get('changes',{}).get('missing_rechecks'),'lost manufacturing evidence')
    require(prior['profile_sha256']==after['profile_sha256'] and
            prior['codesign']['stages'].keys()==after['codesign']['stages'].keys(),'check coverage changed')
    log['changes']=history(prior['findings'],after['findings'])
    require(not any(t['change']=='worse'for t in log['changes']),'new or worse finding')
    def index(t):
        return {(m['id'],tuple(sorted(p['parts']))):p for m in t['motions']for p in m['pairs']}
    a=index(old);b=index(new)
    require(a.keys()==b.keys() and [(m['id'],m['range'])for m in old['motions']]==
        [(m['id'],m['range'])for m in new['motions']],'motion coverage changed')
    for k,x in a.items():
        y=b[k]
        if x['classification']=='bounded':require(y['classification']=='bounded','lost clearance bound')
        elif number(x.get('residual_mm')):
            require(number(y.get('residual_mm')) and y['residual_mm']>=x['residual_mm']-1e-6,'worsened unresolved clearance')
    log['targets']=[]
    for op in job['targets']:
        row=b[op['motion'],tuple(sorted(op['pair']))]
        log['targets'].append(row)
        require(row['classification']=='bounded' and row['interval_lower_mm']>0 and not row['unresolved_segments']
                and row['residual_mm']>=op['minimum_mm'],'target not independently resolved')
    require(log['targets'],'no targets')


def cycle(path,folder,destination,rebuild,parameter=None):
    """One bounded transaction. Failure leaves the input as the sole active revision.
    rebuild is an application-owned callable, never a command read from an input.
    """
    from .review import evaluate
    root=Path(path).resolve().parent
    case=read(path)
    folder=Path(folder).resolve()
    prior=trusted_report(folder,case)
    for name in prior['codesign']['stages']:artifact(folder,prior,name)
    old=artifact(folder,prior,'travel')
    jobs=propose(case,dict(travel=old,parts=key_by_id(case['parts'])))
    require(jobs==prior['closure']['requests'],'proposal mismatch')
    chosen=[j for j in jobs if j['status']=='proposed' and parameter in (None,j['parameter'])]
    work=Path(destination).resolve()
    work.mkdir(parents=True,exist_ok=False)
    log=dict(schema='simplecam.iteration/1',baseline_sha256=digest(case),physical_release=False,
             status='no_action',active_sha256=digest(case),owner_merge=False)
    try:
        if chosen:
            require(not any(x['code'].startswith(('codesign.','source.','dfm.missing'))
                            for x in prior['findings']),'baseline evidence incomplete')
            require(len(chosen)==1,'choose a single independent edit')
            job=chosen[0]
            log['request']=job
            screen=None
            if 'design' in case:
                from . import intent
                intent.verify(case,root)
                prospective=deepcopy(case)
                intent._relocate(prospective,root)
                prospective['revision']+='-'+job['request_sha256'][:10]
                prospective['design']['pending_rebuild']=sorted(job['parts'])
                rule=key_by_id(prospective['closure']['repair']['parameters'])[job['parameter']]
                rule['value_mm']=job['next_mm']
                for fid in rule.get('fits',[]):
                    op=key_by_id(prospective['fits'])[fid]
                    require(op['model']=='pair' and len(op['features'])==len(op['values_mm']),
                            'dependent shape edit requires an owner-authored work order')
                    for i,g in enumerate(rule['fit_gains'][fid]):
                        op['values_mm'][i]+=g*(job['next_mm']-job['prior_mm'])
                        op['features'][i]['mm']=op['values_mm'][i]
                screen=intent.preflight(prospective,root=root,previous=folder/'report.json')
                save(work/'preflight.json',screen)
                require(not any(v['status']=='blocked' for v in screen['findings']),'revised design blocked')
                order=intent.draft(prospective)
                save(work/'design.intent.json',order)
                log['design_sha256']=order['design_sha256']
            delta=rebuild(deepcopy(case),deepcopy(job),work)
            if 'design'in case:require(read(work/'design.intent.json')==order,'changed owner work order')
            cur=candidate(case,job,delta,work,root,prior,log,screen)
            save(work/'case.json',cur)
            report=evaluate(work/'case.json',work/'review',previous=folder/'report.json',codesign=True)
            log['result_sha256']=report['report_sha256']
            new=artifact(work/'review',report,'travel')
            validate(prior,report,old,new,job,log)
            require(read(path)==case and trusted_report(folder,case)==prior,'baseline changed during callback')
            log.update(status='verified_revision',candidate_sha256=digest(cur),unresolved=report['closure']['unresolved'])
    except Exception as ex:
        log.update(status='rolled_back',reason=type(ex).__name__+' '+str(ex)[:500])
    save(work/'iteration.json',log)
    return log
