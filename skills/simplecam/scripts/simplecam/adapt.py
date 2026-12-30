"""Scoped extensions to the existing job, all scoped to the current revision."""
from copy import deepcopy
from pathlib import Path
from . import intent,coordination
from .common import digest,read,save,key_by_id,require,number

def check(case,ctx):
    cfg=case.get('dfma',{})
    out={}
    if 'transmissions'in cfg:
        from . import transmission
        out['transmissions']=transmission.analyze(case,ctx)
    if 'locating' in cfg:
        from . import locating
        out['locating']=locating.analyze(case,ctx)
    if 'loaded'in cfg:
        from . import loaded
        out['loaded']=loaded.analyze(case,ctx)
    if 'learning'in cfg:
        from . import learning
        out['learning']=learning.analyze(case,ctx)
    if 'process' in cfg:
        from . import process_design
        out['process']=process_design.analyze(case,ctx)
    if 'states' in cfg:
        from . import states
        out['states']=states.analyze(case,dict(ctx,extensions=out))
    for row in out.values():
        row.update(case_sha256=digest(case),stage=ctx['stage'],physical_release=False)
    return out

def study(path,review,settings):
    """Reinterpret sealed inputs without altering their work order or signing a new receipt."""
    from .closure import artifact,trusted_report
    from .metrology import resolve
    root=Path(path).resolve().parent
    c=read(path);r=trusted_report(review,c)
    require(r['stage']=='check' and settings and set(settings)<={'transmissions','loaded','learning','process','states','locating'},'analysis scope')
    intent.verify(c,root)
    state={k:artifact(review,r,k)for k in r['codesign']['stages']}
    require(state['intent']['verified'],'prior export unverified')
    for ref in r['manufacturing'].values():intent.checked(ref,review)
    ctx=dict(root=root,parts=key_by_id(c['parts']),profile=r['profile'],stage='check',results=state)
    if c.get('metrology'):ctx['gauging']=resolve(c,root)
    shadow=deepcopy(c)
    # Only the evaluators see the new analysis scope. The historical case retains its identity.
    shadow['dfma']={k:v for k,v in c.get('dfma',{}).items()if k not in ('transmissions','loaded','learning','process','states','locating')}
    shadow['dfma'].update({k:v for k,v in settings.items()if k!='learning'})
    results=check(shadow,ctx)
    if 'learning' in settings:
        from . import learning
        results['learning']=learning.analyze(c,ctx,settings=settings['learning'])
    for doc in results.values():
        doc['advisory_only']=True
        for e in doc.get('proposals',[]):
            if e.get('mode')=='candidate':
                e['mode']='study_only'
                e.pop('proposal_sha256',None)
                e['proposal_sha256']=digest(e)
    doc=dict(schema='simplecam.study/1',case_sha256=digest(c),review=r['report_sha256'],
             settings=settings,results=results,advisory_only=True,physical_release=False)
    return dict(doc,study_sha256=digest(doc))

def prepare(case,root='.',*,source='transmissions'):
    """Compile a fresh owner change request. No proposals are read from external files."""
    require(source in ('learning','transmissions'),'unsupported update')
    screen=intent.preflight(case,root)
    require(source in screen,'enable this extension in a new design order')
    return _compile(case,root,source,screen)

def _compile(case,root,source,screen):
    graph=coordination.graph(case)
    edits=[e for e in screen[source]['proposals']if e['mode']=='candidate']
    proof=dict(schema='simplecam.update/1',source=source,case_sha256=digest(case),
        preflight_sha256=digest(screen),decisions=screen[source],assignments=edits,physical_release=False)
    if not edits:
        state='blocked' if any(x['status']=='blocked'for x in screen['findings']) else 'no_change_or_missing_evidence'
        return dict(proof,status=state,candidate=None)
    out=deepcopy(case);fits=key_by_id(out['fits']);parts=key_by_id(out['parts'])
    ownership=set();touched=set();changed=set()
    for e in edits:
        pid,name=e['part'],e['name']
        group=[x for x in graph if (x['part'],x['name'])==(pid,name)]
        require(e['case_sha256']==digest(case) and group and all(x['auto']for x in group) and
                {x['fit']for x in group}==set(e['interfaces']) and
                (pid,name)not in ownership and not parts[pid]['stock'],'incomplete CAD permission')
        ownership.add((pid,name));changed.add(pid)
        require(not any(m.get('parameter',{}).get('name')==name for m in parts[pid].get('manufacturing',[])),
                'shared manufacturing feature')
        for opposite in ('transmissions','learning'):
            if opposite==source:continue
            require(not any((q.get('part'),q.get('name'))==(pid,name)
                            for q in screen.get(opposite,{}).get('proposals',[])),'multiple update sources')
        for k in e['interfaces']:
            f=fits[k];v=e['new_mm']
            require(k not in touched and number(v) and e['low']-1e-9<=v<=e['high']+1e-9 and
                    f['values_mm'][0]==e['old_mm'] and f['features'][0]['mm']==e['old_mm'],'stale or repeated use')
            if source=='learning':require(not f.get('requires_profile'),'specialized profile')
            f['values_mm'][0]=f['features'][0]['mm']=v
            touched.add(k)
    # A derived phase and its task may repeat the same drive failure. Recheck them
    # on the new candidate; never absorb a distinct path, stop or work-face veto.
    dependent=set()
    if source=='transmissions':
        repairable={r['id'] for r in screen[source]['checks'] if r['link'].get('flat_fit') in touched}
        for row in screen.get('states',{}).get('checks',[]):
            phases=row.get('phases',{})
            op=phases.get('operate',{})
            if (op.get('transmission') in repairable and op.get('drive_status')=='blocked'
                and all(s['status']!='blocked' for k,s in phases.items() if k!='operate')
                and all(op.get(k,{}).get('status')!='blocked' for k in ('work_faces','travel'))):
                dependent.add(row['id'])
    unrelated=[f for f in screen['findings']if f['status']=='blocked' and not (
        (f['code'] in ('states.operate','dfma.phases') and f['target'] in dependent) or
        (f['target'] in touched and f['code']in ('fit.nominal','fit.margin','parameter.range')) or
        (source=='transmissions' and f['code']=='drive.contact' and any(
          row['id']==f['target'] and row['link'].get('flat_fit')in touched for row in screen[source]['checks'])))]
    if unrelated:return dict(proof,status='blocked',blockers=unrelated,candidate=None)
    # Observations cannot ride along to an altered STEP. Preserve obligations and original limits.
    out['revision']+='-'+digest(edits)[:10]
    spec=out.setdefault('design',{})
    spec['pending_rebuild']=sorted(set(spec.get('pending_rebuild',[]))|changed)
    spec['revision_basis']=dict(parent=digest(case),source=source,edits_sha256=digest(edits),
        invalidate=['STEP','fit','insertion','motion','local_load','slicing','measurement','first_article'])
    for j in screen.get('transmissions',{}).get('checks',[]):
        obs=j.get('observations')
        if not obs:continue
        entry=spec.setdefault('drive_allowances',{}).setdefault(j['id'],{})
        for k in ('bore','opening'):entry[k]=max(entry.get(k,0),obs[k]['absolute_mm'])
        entry.update(policy='conservative_projection',source=obs['source_sha256'])
    renew=('metrology','learning_trials','artifacts','drive_trials','process_trials')
    for key in renew:out.pop(key,None)
    spec['revision_basis']['evidence_to_renew']=[k for k in renew if k in case]
    cfg=out.setdefault('closure',{})
    cfg.pop('slicing',None);cfg.pop('intent',None)
    for p in changed:parts[p].pop('dfm',None)
    for check in out.get('codesign',{}).get('coupling',{}).get('checks',[]):check.pop('evidence',None)
    after=intent.preflight(out,root)
    hard=[f for f in after['findings']if f['status']=='blocked']
    if hard:return dict(proof,status='blocked_after_change',blockers=hard,candidate=None)
    return dict(proof,status='rebuild',candidate=out,after_sha256=digest(after))

def run(case,destination,exporter,root='.',*,source='transmissions',collect=None,previous=None):
    """One bounded numerical update. The host is the sole caller of CAD, analysis and slicing."""
    from . import review
    d=Path(destination).resolve();d.mkdir(parents=True,exist_ok=False)
    job=prepare(case,root,source=source)
    save(d/'input.json',case);save(d/'update.json',job)
    proof=dict(source=source,status=job['status'],cad_calls=0,physical_release=False,
               candidate_sha256=digest(job['candidate']),adoption='review_required')
    if job['candidate'] is not None:
        proof.update(cad_calls=1,status='incomplete')
        save(d/'result.json',proof)
        out=intent.build(job['candidate'],d/'cad',exporter,root)
        if collect:out=collect(deepcopy(out),d)
        intent.verify(out,d);save(d/'case.json',out)
        r=review.evaluate(d/'case.json',d/'review',codesign=True,previous=previous)
        proof.update(verify_update(job,out,r),report_sha256=r['report_sha256'])
    save(d/'result.json',proof)
    return proof

def verify_update(job,case,report):
    """Confirm scoped change only. A new observation is necessary to validate a compensation."""
    require(report['case_sha256']==digest(case) and report['stage']=='check' and
            digest({k:v for k,v in report.items() if k!='report_sha256'})==report['report_sha256'],'stale check')
    require(case['design']['revision_basis']['parent']==job['case_sha256'] and
            case['design']['revision_basis']['edits_sha256']==digest(job['assignments']),'unrelated candidate')
    fits=key_by_id(case['fits'])
    keys={k for q in job['assignments']for k in q['interfaces']}
    require(all(fits[k]['values_mm'][0]==q['new_mm']for q in job['assignments']for k in q['interfaces']),
            'CAD dimension drift')
    records=report['findings']
    success=all(all(any(x['target']==k and x['code']==code and x['status']=='pass'for x in records)
                    for code in ('fit.section','fit.budget')) for k in keys)
    if job['source']=='transmissions':
        checked=key_by_id(report['transmissions']['checks'])
        for before in job['decisions']['checks']:
            if before['link'].get('flat_fit') not in keys:continue
            after=checked[before['id']]
            success=success and after['link']==before['link'] and after.get('section',{}).get('status')=='pass' and (
                after.get('reason') in ('bounded','limits_required') and
                after['upper']['backlash_deg']<before['upper']['backlash_deg'] and
                after['nominal']['backlash_deg']<before['nominal']['backlash_deg'])
    hard=[x['code']for x in records if x['status']=='blocked' or x['code'].startswith(('codesign.','intent.stale'))]
    from .comparison import vetoes
    worse=vetoes(report)
    if report.get('changes',{}).get('outstanding'):hard.append('previous.unresolved')
    if success and report.get('codesign',{}).get('stages',{}).get('intent',{}).get('status') in ('blocked',None):
        success=False
    state='rejected' if hard or worse else 'unverified' if not success else (
           'remeasure' if job['source']=='learning' else 'geometry_improved')
    if state=='geometry_improved' and any(row['link'].get('flat_fit') in keys and
            (row['status']!='pass' or row.get('max_backlash_deg') is None) for row in checked.values()):
        state='limits_required'
    if state=='geometry_improved' and 'drive_trials' in case['design']['revision_basis'].get('evidence_to_renew',[]):
        state='remeasure'
    return dict(status=state,verified_dimensions=sorted(keys) if success else [],
                blockers=hard,regressions=worse,physical_release=False,adoption='review_required')
