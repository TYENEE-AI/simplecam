"""Compare paired witnesses without crediting unobserved or removed requirements."""
from collections import defaultdict, Counter
from pathlib import Path
from .common import STATES,number,digest,read

def _values(report,travel):
    out={}
    def add(key,scope,val,direction=1):
        if number(val):
            out[key]=(digest([report.get('profile_sha256'),scope]),val,direction)
    for m in travel.get('motions',[]):
        for p in m['pairs']:
            if p.get('capped'): continue
            key=('gap_mm',m['id'],*sorted(p['parts']))
            basis=[m.get(k)for k in ('unit','range','samples','input_sha256')]+[p.get(k) for k in ('required_mm','budget_mm','relative_offset_mm')]
            add(key,basis,p.get('residual_mm'))
    for x in report.get('transmissions',{}).get('checks',[]):
        add(('reversal_deg',x['id']),x['link'],x.get('upper',{}).get('backlash_deg'),-1)
    for x in report.get('loaded',{}).get('checks',[]):
        add(('local_mm',x['motion'],x['fit']),[x.get(k) for k in ('parts','axis','center_mm','stroke_mm','minimum_radial_mm','motion_sha256','gauge_radial_increment_mm')],
            x.get('radial_lower_mm'))
    for x in report.get('locating',{}).get('checks',[]):
        if x.get('basis')!='step_at_stated_datum':continue
        for end in x.get('ends',[]):
            key=('location_mm',x['id'],end['side'])
            for field in ('lower_margin_mm','upper_margin_mm'):
                add((*key,'end',field),x['criteria_sha256'],end.get(field))
            for guard in end.get('guards',[]):
                add((*key,'guard',guard['id']),x['criteria_sha256'],guard['margin_mm'])
    return out

def compare(old,new,prior=None,current=None):
    """New scope, missing proof, numeric changes and status changes are distinct signals."""
    from . import proof13
    changes=[]
    ot=proof13.task_index(old);nt=proof13.task_index(new)
    held={(f['code'],f['target'],f.get('issue_id')) for f in new.get('changes',{}).get('outstanding',[])}
    def group(doc):
        rows=defaultdict(list)
        for f in [*doc['findings'],*proof13.positives(doc)]:
            key=(f['code'],f['target'],f.get('issue_id'),tuple(sorted(f.get('pair')or f.get('parts',[]))),
                 f.get('motion'),digest([f.get('scope'),(f.get('feature')or{}).get('location')]))
            rows[key].append(f['status'])
        for v in rows.values():v.sort(key=STATES.index,reverse=True)
        return rows
    def classify(k,a,b,change,**info):
        changes.append(dict(key=list(k),before=a,after=b,change=change,**info))
    fixed=Counter((h['code'],h['target'],h.get('issue_id')) for h in new.get('changes',{}).get('history',[])
                  if h['disposition']=='defect_removed')
    a,b=group(old),group(new)
    scope_changed=old.get('profile_sha256')!=new.get('profile_sha256')
    for k in sorted(set(a)|set(b),key=str):
        for i in range(max(len(a[k]),len(b[k]))):
            x=a[k][i] if i<len(a[k]) else None
            y=b[k][i] if i<len(b[k]) else None
            task=k[2] if k[0].startswith('dfma.') and (k[2] in ot or k[2] in nt) else None
            # A policy transition notice describes one comparison. The signed defect
            # ledger, not this notice, carries unresolved obligations into later checks.
            if k[0] in ('revision.rules','revision.recheck') and x=='pass' and y is None:continue
            rebase=scope_changed or (k[:3] in held and y=='pass') or (
                task and x is not None and y is not None and (proof13.task_changed(ot.get(task),nt.get(task)) or
                (y=='pass' and new.get('changes',{}).get('rules_changed'))))
            if x==y and not rebase:continue
            if x=='blocked' and y is None and fixed[k[:3]] and not scope_changed:
                fixed[k[:3]]-=1
                classify(k,x,'retested','improved')
                continue
            classify(k,x,y,'new_coverage' if x is None else 'lost_evidence' if y is None else
                     'changed_basis' if rebase else 'worse' if STATES.index(x)<STATES.index(y) else 'improved')
    a,b=_values(old,prior or {}),_values(new,current or {})
    for k in sorted(set(a)|set(b)):
        u,x,d=a.get(k,(None,None,None));v,y,_=b.get(k,(None,None,None))
        if x is None or y is None or u!=v:
            classify(k,x,y,'new_coverage' if u is None else 'lost_evidence' if v is None else 'changed_basis')
        elif abs(y-x)>1.e-6:
            classify(k,x,y,'margin_loss' if (y-x)*d<0 else 'margin_gain',delta=y-x,basis=u)
    return dict(changes=changes,counts=dict(Counter(x['change'] for x in changes)),physical_release=False)

def paired(previous,report,state):
    from .closure import artifact
    old=read(previous);prior={}
    if 'travel' in old.get('codesign',{}).get('artifacts',{}):
        try:prior=artifact(Path(previous).parent,old,'travel')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            return dict(compare(old,report),missing_prior_travel=str(exc)[:160])
    # Earlier stages emitted alerts only. Recover successfully located intervals from signed rows.
    if 'localcheck' in old.get('codesign',{}).get('artifacts',{}):
        try:regions=artifact(Path(previous).parent,old,'localcheck')
        except (OSError,ValueError,KeyError,TypeError):regions={}
        known={(x['target'],x.get('issue_id')) for x in old['findings'] if x['code']=='dfm.local.region'}
        for part in regions.get('parts',[]):
            for row in part['regions']:
                pid,uid=part['id'],'/'.join(row['fit_ids'])
                if row['status']=='pass' and (pid,uid) not in known:
                    old['findings'].append(dict(code='dfm.local.region',status='pass',target=pid,
                                               parts=[pid],issue_id=uid))
    result=compare(old,report,prior,state.get('travel',{}))
    result['missing_stages']=sorted(set(old.get('codesign',{}).get('stages',{}))-set(state))
    return result

def vetoes(report):
    ledger=report.get('closure',{}).get('paired')
    if ledger is None:return [q for q in report.get('closure',{}).get('changes',[]) if q['change']=='worse']
    return [dict(change='lost_evidence',key=[s]) for s in ledger.get('missing_stages',[])]+[q for q in ledger['changes'] if q['change'] in ('worse','margin_loss','lost_evidence','changed_basis')]+(
        [dict(change='lost_evidence',key=['travel'])] if ledger.get('missing_prior_travel') else [])
