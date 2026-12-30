"""First-order bilateral guide constraints and bounded straight travel.
The guide model is a design declaration. Only specific stop/clearance witnesses
and nominal translations are checked on the current assembly solids.
"""
from copy import deepcopy
from .common import digest,require,item,number,key_by_id,STATES
from .geometry import vec,step_shape


from . import authority

def _unit(v):
    import numpy as np
    require(vec(v) and abs(np.linalg.norm(v)-1)<1e-7,'unit vector required')
    return np.asarray(v,dtype=float)


def mobility(g):
    """Nullity alone misses a lost required axis exchanged for an unintended one."""
    import numpy as np
    origin=g['origin_mm']
    require(vec(origin),'rigid body datum')
    guides=key_by_id(g['guides'])
    rows=[]
    for q in guides.values():
        n=_unit(q['normal'])
        require(vec(q['point_mm']),'guide point')
        rows.append(np.r_[n,np.cross(np.subtract(q['point_mm'],origin),n)])
    A=np.array(rows).reshape((-1,6))
    length=max(1.,float(np.linalg.norm(A[:,3:],axis=1).max(initial=0)))
    A[:,3:]/=length
    modes=list(g['free'])
    if 'travel' in g:modes.append(dict(kind='slide',axis=g['travel']['axis']))
    B=[]
    for m in modes:
        d=_unit(m['axis'])
        require(m['kind'] in ('slide','rotate'),'motion type')
        B.append(np.r_[d,[0.]*3] if m['kind']=='slide' else np.r_[[0.]*3,d])
    B=np.array(B).reshape((-1,6))
    def rank(a):return int(np.linalg.matrix_rank(a,tol=1e-8)) if a.size else 0
    require(rank(B)==len(modes),'dependent design freedoms')
    rank_a=rank(A)
    lost=rank(A@B.T)
    extra=6-rank_a-(len(modes)-lost)
    redundant=len(rows)-rank_a
    basis=[];dependent=[]
    for i,key in enumerate(guides):
        if rank(A[basis+[i]])>len(basis):basis.append(i)
        else:dependent.append(key)
    blocked=[dict(index=i,by=[k for k,x in zip(guides,A@mode)if abs(x)>1e-8])
             for i,mode in enumerate(B) if np.linalg.norm(A@mode)>1e-8]
    near=any(1e-10<x<1e-6 for x in np.linalg.svd(A,compute_uv=False))
    return dict(rank=rank_a,free_dof=6-rank_a,expected=len(B),lost_dof=lost,extra_dof=extra,
                redundant=redundant,dependent=dependent,restricted_modes=blocked,near_singular=near,
                model='declared_bilateral_first_order',length_scale_mm=length,
                status='unknown' if near or (redundant and not (lost or extra)) else
                       'blocked' if lost or extra else 'pass')


def _gap(spec,n,offset):
    import numpy as np
    a,b=spec['moving_mm'],spec['fixed_mm']
    require(vec(a) and vec(b),'opposed datum points')
    p=np.subtract(a,n*offset)
    d=np.subtract(b,p)
    gap=float(d@n)
    require(np.linalg.norm(d-n*gap)<1e-6,'non-axial witness')
    return gap,p.tolist()


def _faces(ctx,moving,fixed,p,q,n):
    import numpy as np
    import build123d as bd
    from .witnesses import support
    out=[]
    for k,point,direction in [(moving,p,n),(fixed,q,-n)]:
        body=step_shape(ctx['parts'][k],ctx['root'])
        hits=support(k,body,np.array(point),{})
        require(len(hits)==1,'missing or ambiguous plane')
        ix,normal=next(iter(hits.items()))
        require(body.faces()[ix-1].geom_type==bd.GeomType.PLANE and normal@direction>.999999,
                'opposed planar normals required')
        out.append(dict(part=k,point_mm=point,face_one_based=ix,sha256=ctx['parts'][k]['sha256']))
    return out


def _inspect(g,ctx,params,windows):
    from .states import _stop
    body=g['part'];ref=g['reference']
    require(body!=ref and {body,ref}<=ctx['parts'].keys(),'unknown or self reference')
    m=mobility(g)
    row=dict(id=g['id'],part=body,mobility=m,ends=[],status=m['status'])
    t=g.get('travel')
    if t is None:return row
    axis=_unit(t['axis'])
    for side,sign in [('negative',-1),('positive',1)]:
        spec=t.get(side)
        if not spec:
            row['ends'].append(dict(side=side,status='blocked',reason='unbounded_end'))
            continue
        n=axis*sign
        mate=spec['part']
        require(mate in ctx['parts'] and mate!=body,'invalid stop owner')
        gap,a=_gap(spec,n,0.)
        lo=spec['min_mm'];hi=spec.get('max_mm')
        loss=spec['loss_mm'];gain=spec['gain_mm']
        require(all(number(v)and v>=0 for v in (lo,loss,gain))and
                (hi is None or (number(hi)and hi>=lo)),'invalid stop budget')
        low=gap-loss;high=gap+gain
        ok=low>=lo-1e-8 and (hi is None or high<=hi+1e-8) and gap>1e-6
        end=dict(side=side,part=mate,gap_mm=gap,interval_mm=[low,high],
                 lower_margin_mm=low-lo,upper_margin_mm=None if hi is None else hi-high,
                 status='pass' if ok else 'blocked',guards=[])
        row['ends'].append(end)
        if ctx['stage']=='check' and gap>1e-6:
            evidence=_stop(ctx,body,dict(spec,min_mm=0,max_mm=gap+1e-6))
            end.update(evidence=evidence,status=max(end['status'],evidence['status'],key=STATES.index))
        for k,guard in key_by_id(spec.get('guards',[])).items():
            obstacle=guard['part'];name=guard.get('parameter')
            require(obstacle!=body and obstacle in ctx['parts'],'invalid guard owner')
            pid=(body,name)
            require(name is None or pid in params,'unbound clearance dimension')
            value=params[pid]['value_mm'] if name else 0.
            initial,p=_gap(guard,n,value)
            required=guard['min_mm'];err=guard['budget_mm']
            require(all(number(x)and x>=0 for x in (required,err)),'invalid differential error budget')
            clearance=initial-gap
            residual=clearance-err-required
            if name:windows.setdefault(pid,[]).append((g['id'],value-residual))
            witness=dict(id=k,part=obstacle,initial_mm=initial,at_stop_mm=clearance,
                         margin_mm=round(residual,10),parameter=name,status='blocked' if residual< -1e-8 else 'pass')
            if ctx['stage']=='check':
                witness['faces']=_faces(ctx,body,obstacle,p,guard['fixed_mm'],n)
            end['guards'].append(witness)
            end['status']=max(end['status'],witness['status'],key=STATES.index)
    row['status']=max([m['status']]+[e['status']for e in row['ends']],key=STATES.index)
    return row


def _params(cfg,parts,case):
    taken={(x['part'],x['name'])for x in case['dfma'].get('drivers',[])}
    taken.update((x['part'],x['name'])for f in case.get('fits',[])if (x:=f.get('parameter')))
    taken.update((k,p.get('parameter',{}).get('name',p.get('name')))for k,v in parts.items()for p in v.get('manufacturing',[]))
    params={}
    for d in cfg.get('parameters',[]):
        k=d['part'],d['name']
        lo,hi=d['limits_mm'];inc=d['increment_mm'];v=d['value_mm']
        require(k not in params and k not in taken and k[1] and not parts[k[0]]['stock'],'locked or shared owner dimension')
        require(all(map(number,(lo,hi,v,inc))) and 0<=lo<=v<=hi and inc>0 and hi/inc<=1e6,
                'nonnegative clearance offset and finite owner grid')
        minimum=d.get('min_nonzero_mm',lo)
        require(number(minimum) and lo<=minimum<=hi and (v==0 or v>=minimum),'minimum nonzero feature')
        require(authority.resolve(case) is not None and type(d['auto'])==bool and type(d['complete'])==bool,'CAD ownership')
        params[k]=d
    return params


def analyze(case,ctx):
    import math
    cfg=case['dfma']['locating']
    groups=key_by_id(cfg['groups'])
    require(groups,'empty locating contract')
    params=_params(cfg,ctx['parts'],case)
    checks=[];findings=[];windows={};proposals=[]
    for k,g in groups.items():
        try:
            row=_inspect(g,ctx,params,windows)
        except Exception as exc:
            row=dict(id=k,status='unknown',reason=str(exc)[:220])
        row['basis']=('step_at_stated_datum' if ctx['stage']=='check' and g.get('travel') and
                      'reason' not in row else 'declared')
        checks.append(row)
        owners={g['part'],g['reference']}
        for spec in (g.get('travel',{}).get(side)for side in ('negative','positive')):
            if spec:owners.update([spec['part']]+[h['part']for h in spec.get('guards',[])])
        policy=dict(group=g,parameters=[{i:v for i,v in d.items()if i!='value_mm'}
                    for (part,_),d in params.items()if part==g['part']])
        row['criteria_sha256']=digest(policy)
        findings.append(item('retain','@locating/'+k,row['status'],'locating.constraint',
            row.get('reason','仅核对声明的自由度、限位和终点净距。'),
            '复查导向、紧约束、失位终点和相邻面。',parts=sorted(owners),scope=digest(policy),issue_id=k,
            proof=dict(id=k,feature='axial_clearance',method=row['basis'],op='min',unit='mm',limit=0,
                       criteria=digest(policy),coverage='measured' if row['basis']=='step_at_stated_datum' else 'declared')))
    for pid,d in params.items():
        require(pid in windows or any(r.get('reason') for r in checks),'unused clearance parameter')
        if pid not in windows:continue
        need=max(x[1]for x in windows[pid]);step=d['increment_mm']
        if need<=d['value_mm']+1e-8:continue
        lo,hi=d['limits_mm']
        v=round(lo+math.ceil((max(need,d.get('min_nonzero_mm',lo))-lo-1e-9)/step)*step,10)
        mode='no_window' if v>hi else 'candidate' if d['auto'] and d['complete'] else 'approval_required'
        proposals.append(dict(part=pid[0],name=pid[1],old_mm=d['value_mm'],new_mm=v if v<=hi else None,
            required_mm=need,interfaces=sorted({x[0]for x in windows[pid]}),mode=mode))
    return dict(schema='simplecam.locating/1',checks=checks,findings=findings,proposals=proposals,
                status=max((r['status']for r in checks),key=STATES.index),physical_release=False)

def revise(case,screen,root):
    from .intent import preflight
    plan=screen['locating']
    edits=plan['proposals']
    if any(r['status']=='unknown'for r in plan['checks']):return 'verify_location',None
    if not edits or any(e['mode']=='no_window' for e in edits):return 'revise_interface',None
    if any(e['mode']!='candidate' for e in edits):return 'approval_required',None
    if case.get('metrology',{}).get('targets') or case.get('drive_trials'):return 'rebind_metrology',None
    candidate=deepcopy(case)
    cfg=candidate['dfma']['locating']
    params={(d['part'],d['name']):d for d in cfg['parameters']}
    for e in edits:params[e['part'],e['name']]['value_mm']=e['new_mm']
    candidate['revision']+='-'+digest(edits)[:10]
    design=candidate.setdefault('design',{})
    changed={e['part'] for e in edits}
    design['pending_rebuild']=sorted(set(design.get('pending_rebuild',[]))|changed)
    design['revision_basis']=dict(parent=digest(case),source='locating',edits_sha256=digest(edits),
        invalidate=['STEP','fit','motion','insertion','slicing','measurement','first_article'])
    for p in candidate['parts']:
        if p['id'] in changed:p.pop('dfm',None)
    for job in candidate.get('codesign',{}).get('coupling',{}).get('checks',[]):
        if job.get('part') in changed:job.pop('evidence',None)
    for key in ('slicing','intent'):candidate.get('closure',{}).pop(key,None)
    for key in ('artifacts','learning_trials','process_trials'):candidate.pop(key,None)
    fresh=preflight(candidate,root)
    if fresh['locating']['status']!='pass' or any(x['status']=='blocked' for x in fresh['findings']):
        return 'revise_interface',None
    return 'rebuild',candidate


def verify(decision,case,after,prior):
    from .comparison import vetoes
    from .intent import draft
    candidate=decision['candidate']
    rows=after.get('locating',{}).get('checks',[])
    keys={k for e in decision['location_edits'] for k in e['interfaces']}
    proof={k:any(r['id']==k and r['basis']=='step_at_stated_datum' and r['status']=='pass'
                 for r in rows) for k in sorted(keys)}
    failures=[x['code']for x in after['findings'] if x['status']=='blocked']
    if draft(candidate)!=draft(case):failures.append('contract.changed')
    if not all(proof.values()) or after.get('locating',{}).get('status')!='pass':
        failures.append('locating.unverified')
    if after['codesign']['stages'].get('intent',{}).get('status') in ('blocked',None):
        failures.append('intent.unverified')
    if prior and after['changes'].get('outstanding'):failures.append('previous.unresolved')
    if prior and not after.get('closure',{}).get('paired'):failures.append('comparison.missing')
    changes=vetoes(after) if prior else []
    ready=not failures and not changes
    return dict(status='geometry_improved' if ready else 'rejected',closed=sorted(keys) if ready else [],
                proof=proof,rejected_by=failures,regressions=changes,adoption='review_required',
                comparison='paired' if prior else 'preflight_to_CAD',
                pending=[t['id']for t in after.get('obligations',{}).get('requests',[])])
