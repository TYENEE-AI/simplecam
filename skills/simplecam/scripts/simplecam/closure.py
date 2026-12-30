"""Small file boundary for design owners. No native CAD macros are accepted from cases."""
from pathlib import Path
from collections import Counter
from .common import digest,read,save,sha,require,key_by_id,number,STATES


def locate(path,folder,out):
    from . import view3d
    c=read(path)
    r=trusted_report(folder,c)
    ctx=dict(root=Path(path).resolve().parent,parts=key_by_id(c['parts']),profile=r['profile'])
    for key in ('contacts','kinematics','travel'):
        ctx[key]=artifact(folder,r,key)
    require(ctx['contacts'].get('pairs') is not None,'no contact results')
    require(Path(out).suffix.lower()=='.html','output HTML required')
    Path(out).parent.mkdir(parents=True,exist_ok=True)
    view3d.write(c,ctx,ctx['contacts'],Path(out))
    return dict(file=str(out),sha256=sha(out),pairs=len(ctx['contacts']['pairs']),physical_release=False)


def trusted_report(folder,case):
    r=read(Path(folder)/'report.json')
    seal=r.pop('report_sha256')
    require(seal==digest(r) and r['case_sha256']==digest(case),'report binding mismatch')
    return dict(r,report_sha256=seal)


def artifact(folder,r,key):
    ref=r['codesign']['artifacts'][key]
    f=Path(folder)/(key+'.json')
    require(sha(f)==ref['sha256'],'stale artifact '+key)
    a=read(f);seal=a.pop('result_sha256')
    require(digest(a)==seal and a['case_sha256']==r['case_sha256'],'stage binding '+key)
    return a


def risks(findings):
    # Include multiplicity. A warning on another pair cannot replace the previous one.
    result=Counter()
    for x in findings:
        if x['status']=='pass':continue
        ident=[x['question'],x['code'],x['target'],sorted(x.get('pair') or x.get('parts',[])),
               (x.get('feature')or{}).get('location'),x.get('issue_id'),x.get('scope'),x.get('motion')]
        result[digest(ident),x['status']]+=1
    return result


def history(before,after):
    old=risks(before);new=risks(after)
    # Associate worst with worst, without trading one defect for another.
    track=[]
    for h in sorted({k for k,_ in old}|{k for k,_ in new}):
        def ordered(v):return [s for s in STATES[:0:-1] for _ in range(v[h,s])]
        a,b=ordered(old),ordered(new)
        for i in range(max(len(a),len(b))):
            x=a[i] if i<len(a) else 'pass';y=b[i] if i<len(b) else 'pass'
            if x!=y:track.append(dict(id=h,prior=x,current=y,
                change='worse' if STATES.index(y)>STATES.index(x) else 'requires_recheck'))
    return track


def propose(case,state):
    """Select smallest admissible scalar change from an owner's linear sensitivity.
    Derivatives are only for proposing a revision. Acceptance always remeasures the new geometry.
    """
    rules=case['closure'].get('repair',{}).get('parameters',[])
    jobs=[]
    pairs={(m['id'],tuple(sorted(r['parts']))):r for m in state.get('travel',{}).get('motions',[])for r in m['pairs']}
    for name,r in key_by_id(rules).items():
        members=r['parts']
        require(members and len(members)==len(set(members)) and all(not state['parts'][k]['stock'] for k in members),
                'only distinct adjustable parts')
        old=r['value_mm'];lo,hi=r['range_mm'];step=r['increment_mm']
        require(all(number(x)for x in [old,lo,hi,step]) and lo<=old<=hi and step>0 and (hi-lo)/step<=10000,
                'finite bounded parameter search')
        needs=[];ok=True
        for op in r['responses']:
            pair=op['pair']
            require(len(pair)==2 and set(members)&{k.split('::')[0]for k in pair},'unrelated edit')
            row=pairs.get((op['motion'],tuple(sorted(pair))))
            gain=op['gain'];goal=op['minimum_mm']
            require(number(gain) and gain and number(goal) and goal>0,'signed sensitivity and positive residual target required')
            if not row or row['classification']not in ('bounded','budget_exhausted'):
                ok=False;continue
            needs.append(dict(motion=op['motion'],pair=pair,gain=gain,minimum_mm=goal,residual_mm=row['residual_mm']))
        candidates=[]
        if ok and any(op['residual_mm']<op['minimum_mm'] for op in needs):
            for i in range(1,int((hi-lo)/step+1.000001)):
                for delta in (-i*step,i*step):
                    v=round(old+delta,9)
                    if v!=old and lo-1e-9<=v<=hi+1e-9 and all(op['residual_mm']+op['gain']*delta>=op['minimum_mm']-1e-9 for op in needs):
                        candidates.append(v)
                if candidates:break
        status='proposed' if candidates else 'unknown' if not ok or not needs else 'satisfied' if all(
            t['residual_mm']>=t['minimum_mm']for t in needs) else 'no_feasible_step'
        req=dict(parameter=name,parts=members,owner='CAD',prior_mm=old,
                 next_mm=candidates[0]if candidates else None,status=status,targets=needs,
                 source_sha256={k:state['parts'][k]['sha256'] for k in members},input_sha256=digest(case),
                 rule_sha256=digest(r),physical_release=False)
        jobs.append(dict(req,request_sha256=digest(req)))
    return jobs


def finish(case,ctx,report,previous):
    state=ctx['results']
    changes=history(read(previous)['findings'],report['findings']) if previous else []
    jobs=propose(case,state)
    scope=dict(units='mm',profile_sha256=report['profile_sha256'],revision=case['revision'],
        rules_sha256=report.get('rules',{}).get('active_sha256'),manufacturing=report.get('manufacturing',{}),
        instances={i:{k:p.get(k) for k in ('stock','sha256','matrix_mm','rotation','material','lot')}
                   for i,p in state['parts'].items()},
        fits=report['fit_hashes'],stages=report['codesign']['artifacts'],
        assembly_sha256=digest(case.get('assembly')),conditions_sha256=digest(case.get('codesign')),
        checks_not_requested=sorted(set(('calibration','orientation','localcheck','connections','contacts','slicing','intent'))-state.keys()))
    summary=dict(schema='simplecam.closure/1',case_sha256=digest(case),physical_release=False,
                 scope=scope,scope_sha256=digest(scope),
                 changes=changes,requests=jobs,
                 tracked=sum(risks(report['findings']).values()),
                 unresolved={k:val['status'] for k,val in report['codesign']['stages'].items() if val['status']!='pass'})
    if previous:
        from .comparison import paired
        summary['paired']=paired(previous,report,state)
        # Keep the alert roll-up consistent with the paired, positive witnesses.
        confirmed={tuple(x['key'][:3])for x in summary['paired']['changes']
                   if x['change']=='improved' and x['after']=='pass'}
        from .proof13 import positives
        cleared={k for k,_ in risks([dict(r,status='unknown')for r in
                 [*report['findings'],*positives(report)] if r['status']=='pass' and
                 (r['code'],r['target'],r.get('issue_id')) in confirmed])}
        for row in changes:
            if row['current']=='pass' and row['id']in cleared:row['change']='improved'
    if 'intent' in state:
        result=state['intent']
        decisions=result.get('decisions',[])
        summary['clearance']=dict(verified=result.get('verified',False),raw=sum(
            m['counts'].get('budget_exhausted',0) for m in state.get('travel',{}).get('motions',[])),
            profiled=sum(x['clearance']=='conditional_bound' for x in decisions),
            defined_limits=sum(x['functional_limits_complete']for x in decisions),
            open=sum(x['clearance']=='unresolved' for x in decisions) if result.get('verified') else None,
            evidence='intent.json',physical_release=False)
    save(ctx['out']/'closure.json',summary)
    return summary
