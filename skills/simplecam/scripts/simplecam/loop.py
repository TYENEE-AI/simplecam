"""One scoped revision per host call. No command strings, macros or physical release."""
from pathlib import Path
from time import monotonic
from copy import deepcopy
from . import intent,review,coordination
from .common import digest,read,save,require,key_by_id,sha
from .closure import trusted_report,history,artifact

from . import authority

def _blocked(r):
    return [f for f in r['findings'] if f['status']=='blocked']

def plan(case,root='.'):
    screen=intent.preflight(case,root)
    hard=_blocked(screen)
    from . import adapt
    sources=[k for k in ('transmissions','learning') if any(q.get('mode')=='candidate'
             for q in screen.get(k,{}).get('proposals',[]))]
    def decision(action,owner,job=None,**why):
        return dict(action=action,reason=dict(owner=owner,**why),preflight=screen,job=job,
                    candidate=job['candidate'] if job else None,physical_release=False)
    seat=screen.get('locating')
    if seat and seat['status']!='pass':
        from .locating import revise
        if sources or any(f['code']!='locating.constraint' for f in hard):
            return decision('resolve_dependencies','Agent',conflicting_sources=sources+['locating'])
        action,candidate=revise(case,screen,root)
        result=decision(action,authority.owner(case) if action in ('approval_required','rebuild') else 'Agent',source='locating')
        result.update(candidate=candidate,location_edits=seat['proposals'] if candidate else [])
        return result
    if len(sources)>1:return decision('resolve_dependencies','Agent',conflicting_sources=sources)
    if sources:
        job=adapt._compile(case,root,sources[0],screen)
        if job['candidate'] is not None:return decision('rebuild',authority.owner(case),job,source=sources[0])
    conflicts=[q for q in screen.get('transmissions',{}).get('checks',[]) if q['status']=='blocked']
    if conflicts:
        route='revise_interface'
        if any(x['reason'].startswith(('invalid_drive','physical_trial')) for x in conflicts):route='verify_interface'
        elif all(x.get('allowed_flat_mm') and not x.get('constraint') for x in conflicts):route='bind_parameters'
        return decision(route,'Agent' if route=='revise_interface' else authority.owner(case),
            conflicts=[dict(drive=x['id'],reason=x['reason'],axial=x.get('axial'),best=x.get('best_limit'),
                       window=x.get('allowed_flat_mm'),constraint=x.get('constraint')) for x in conflicts],next_step='rethink' if case.get('dfam') else 'interface')
    if sources:return decision('resolve_dependencies','Agent',job,blockers=job.get('blockers',[]))
    choice=coordination.route(case,screen)
    if not hard:choice=dict(action='build')
    if not choice:choice=dict(action='review_conflict')
    routing=choice['action']
    edits=screen['edits']
    candidate=None
    if routing=='parameters':
        owners={(a['part'],a['name']) for a in coordination.graph(case) if a['auto']}
        assigned={(e['part'],e['name']) for e in edits['assignments']}
        if not assigned<=owners or edits['manufacturing']:
            routing='approval_required'
        elif case.get('metrology',{}).get('targets'):
            # The dimension used to select that observation is changing.
            routing='rebind_metrology'
        else:
            candidate=intent.propose_dimensions(case,root)
            after=intent.preflight(candidate,root)
            if any(x['change']=='worse' for x in history(screen['findings'],after['findings'])):
                candidate=None;routing='review_regression'
            else:routing='rebuild'
    if routing=='build':candidate=deepcopy(case)
    return dict(action=routing,reason=choice,preflight=screen,candidate=candidate,physical_release=False)

def _measure(before,after,decision,review0=None,case=None):
    from .comparison import vetoes
    if decision.get('location_edits'):
        from .locating import verify
        return verify(decision,case,after,review0)
    if decision.get('job'):
        from .adapt import verify_update
        job=decision['job']
        result=verify_update(job,case,after)
        keys={k for q in job['assignments'] for k in q['interfaces']}
        confirmed=result['verified_dimensions']
        return dict(result,closed=confirmed if result['status']=='geometry_improved' else [],
                    proof={k:k in confirmed for k in sorted(keys)},rejected_by=result['blockers'],
                    comparison='paired' if review0 else 'preflight_to_CAD',
                    pending=[t['id'] for t in after.get('obligations',{}).get('requests',[])])
    edited=decision['preflight']['edits']['assignments'] if decision['action']=='rebuild' else []
    scope={k for row in edited for k in row['interfaces']}
    fitproof={}
    for k in sorted(scope):
        rows=[x for x in after['findings'] if x['target']==k]
        fitproof[k]=all(any(x['code']==code and x['status']=='pass' for x in rows)
                        for code in ('fit.budget','fit.section')) and not any(
                            x['status'] in ('blocked','unknown') for x in rows if x['code'].startswith('fit.'))
    required={f['target'] for f in _blocked(before)}
    worse=vetoes(after) if review0 else []
    failed=[x['code'] for x in _blocked(after)]
    if review0:
        lost=set(review0.get('codesign',{}).get('stages',{}))-set(after['codesign']['stages'])
        failed.extend('stage.'+k for k in sorted(lost))
        if after['changes']['outstanding']:failed.append('previous.unresolved')
    stage_ok=(after['codesign']['stages'].get('intent',{}).get('status')=='pass' and
              any(x['code']=='intent.bound' and x['status']=='pass' for x in after['findings']) and
              not any(x['code'] in ('codesign.intent','calibration.rebind') and x['status']!='pass'
                      for x in after['findings']))
    resolved=bool(scope) and required<=scope and all(fitproof.values()) and stage_ok
    status=('rejected' if worse or failed or not stage_ok else
            'verified_fit' if resolved else 'incomplete' if scope else 'screened')
    return dict(status=status,closed=sorted(scope) if status=='verified_fit' else [],proof=fitproof,
                rejected_by=failed,regressions=worse,comparison='paired' if review0 else 'preflight_to_CAD',
                pending=[t['id'] for t in after.get('obligations',{}).get('requests',[])],
                open_findings=sum(x['status']!='pass' for x in after['findings']))

def run(case,destination,exporter,root='.',*,collect=None,previous=None,baseline=None):
    """Trusted Python host provides CAD and optional evidence callbacks. One rebuild maximum.
    previous = prior checked report file, baseline = its case file. No automatic adoption.
    """
    started=monotonic()
    folder=Path(destination).resolve();folder.mkdir(parents=True,exist_ok=False)
    initial=deepcopy(case);intent._relocate(initial,root)
    prior=None
    require(bool(previous)==bool(baseline),'supply both previous and baseline')
    if previous:
        prior=trusted_report(Path(previous).parent,read(baseline))
        require(prior==read(previous) and prior['stage']=='check' and prior['project']==case['project'],'invalid baseline')
    save(folder/'input.json',initial)
    decision=plan(initial,root)
    save(folder/'decision.json',decision)
    log=dict(schema='simplecam.loop/1',project=case['project'],decision_sha256=digest(decision),
             action=decision['action'],status='stopped',cad_calls=0,physical_release=False)
    def finish():
        log.update(elapsed_s=round(monotonic()-started,4))
        save(folder/'loop.json',dict(log,record_sha256=digest(log)))
        return log
    new=decision['candidate']
    if not new:return finish()
    if prior:
        require(prior['profile_sha256']==decision['preflight']['profile_sha256'],'new process needs separate comparison')
        log.update(baseline=intent.reference(baseline),previous=intent.reference(previous))
    def owner(doc,path):
        log['cad_calls']+=1
        return exporter(doc,path)
    try:
        out=intent.build(new,folder/'cad',owner,root)
        if collect:
            out=collect(deepcopy(out),folder)
        intent.verify(out,folder)
        save(folder/'case.json',out)
        result=review.evaluate(folder/'case.json',folder/'review',previous=previous,codesign=True)
        log.update(_measure(decision['preflight'],result,decision,prior,out),report_sha256=result['report_sha256'])
        return finish()
    except Exception as exc:
        log.update(status='failed',error=str(exc)[:240]);finish()
        raise

def observation(folder,trial):
    """Optional measured field outcomes, separate from the digital fit verdict."""
    folder=Path(folder)
    c=read(folder/'case.json');r=trusted_report(folder/'review',c)
    require(trial['report_sha256']==r['report_sha256'] and trial['operator'].strip() and
            trial['sample_id'].strip() and trial['lot'].strip(),'unbound first article')
    require(all(type(trial[k]) is bool for k in ('first_install','removable')) and
            type(trial['prints']) is int and trial['prints']>=1,'invalid trial observations')
    require(trial['steps']=={p['id']:p['sha256'] for p in c['parts']},'part identity mismatch')
    require(intent.checked(trial['evidence'],folder).stat().st_size>0,'missing observations')
    return dict(trial,source='field_record',physical_release=False)

def verified(folder,trial=None):
    """Recompute a reusable example from an intact local record. Never import its parameter value."""
    folder=Path(folder)
    record=read(folder/'loop.json')
    seal=record.pop('record_sha256')
    require(seal==digest(record) and record.get('cad_calls')==1,'incomplete run')
    initial=read(folder/'input.json');decision=read(folder/'decision.json')
    require(digest(decision)==record['decision_sha256'] and digest(initial)==decision['preflight']['case_sha256']
            and decision['action']==record['action']=='rebuild','not a bound repair')
    require(digest(plan(initial,folder))==digest(decision),'stale decision')
    case=read(folder/'case.json');order,receipt=intent.verify(case,folder)
    require(digest(intent.draft(decision['candidate']))==digest(order),'design drift')
    review1=trusted_report(folder/'review',case)
    require(review1['report_sha256']==record['report_sha256'],'different review')
    for name in review1['codesign']['stages']:artifact(folder/'review',review1,name)
    for ref in review1['manufacturing'].values():intent.checked(ref,folder/'review')
    for part in case['parts']:
        if part.get('dfm') and 'file' in part['dfm']:intent.checked(part['dfm'],folder)
    prior=None
    if 'previous'in record:
        prior=trusted_report(intent.checked(record['previous'],folder).parent,read(intent.checked(record['baseline'],folder)))
        require(review1['changes']['previous_sha256']==prior['report_sha256'],'baseline drift')
    proof=_measure(decision['preflight'],review1,decision,prior,case)
    require(all(record[k]==v for k,v in proof.items()),'changed verdict')
    field=observation(folder,trial) if trial is not None else None
    if decision.get('location_edits'):
        return [dict(scope_sha256=digest(f['scope']),scope=f['scope'],fit=f['issue_id'],project=case['project'],
                     issue=['locating.constraint'],action='relieve',result=proof['status'],reasons=proof['rejected_by'],
                     measured_section=proof['proof'][f['issue_id']],trial=field,report=review1['report_sha256'],
                     physical_release=False) for f in review1['locating']['findings'] if f['issue_id'] in proof['proof']]
    fits=key_by_id(case['fits'])
    rows=[]
    for edit in (decision.get('job') or decision['preflight']['edits'])['assignments']:
        for k in edit['interfaces']:
            f=fits[k];p=key_by_id(case['parts'])[edit['part']]
            scope=dict(profile=review1['profile_sha256'],material=p.get('material'),kind=f['kind'],
                       model=f['model'],rotation=p.get('rotation'),process=review1['profile']['process'])
            rows.append(dict(scope=scope,scope_sha256=digest(scope),fit=k,project=case['project'],
                issue=[x['code'] for x in _blocked(decision['preflight']) if x['target']==k],
                action=edit.get('source','intersect_shared_range'),result=proof['status'],reasons=proof['rejected_by'],
                measured_section=proof['proof'][k],trial=field,report=review1['report_sha256'],physical_release=False))
    return rows

def search(folders,*,scope_sha256=None,exclude_project=None,observations=None):
    seen=set();rows=[]
    for folder in folders:
        for row in verified(folder,(observations or {}).get(str(folder))):
            identity=(row['report'],row['fit'])
            if identity in seen or row['project']==exclude_project:continue
            if scope_sha256 and row['scope_sha256']!=scope_sha256:continue
            rows.append(row);seen.add(identity)
    return dict(schema='simplecam.examples/1',examples=rows,advisory_only=True,physical_release=False)
