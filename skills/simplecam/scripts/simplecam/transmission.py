"""Rigid backlash and assembly feasibility. No torque or fatigue certification."""
from math import acos,asin,sin,atan2,hypot,pi,degrees,radians,sqrt,ceil
from .common import item,key_by_id,require,number,digest,STATES
from .fits import interval

def double_flat(diameter,flat,opening,*,bore=None,offset=0):
    """Exact centered contact with parallel faces. Offset subtracts from the nearer flat."""
    require(all(number(x) for x in (diameter,flat,opening,offset)) and
            0<flat<diameter and opening>0 and offset>=0,'invalid double-flat profile')
    if bore is not None:
        require(number(bore) and 0<opening<bore,'invalid housing diameter')
        if bore<=diameter+2*offset:return dict(state='radial_interference')
    effective=opening-2*offset
    if effective<flat-1e-10:return dict(state='flat_interference')
    if effective>=diameter:return dict(state='free_spin')
    theta=degrees(acos(flat/diameter)-acos(max(effective,flat)/diameter))
    return dict(state='engaging',backlash_deg=2*theta,stops_deg=[-theta,theta],
                lever_mm=.5*sqrt(diameter**2-max(effective,flat)**2))

def polygon(pin,opening):
    """First opposing stops for convex, CCW, centered polygon profiles. No angular stepping."""
    def validate(v):
        require(isinstance(v,list) and 3<=len(v)<=256 and
                all(len(p)==2 and all(map(number,p)) for p in v),'simple polygon required')
        ends=[]
        for (x,y),(u,w) in zip(v,v[1:]+v[:1]):
            a,b=w-y,x-u
            n=hypot(a,b)
            require(n>1e-9,'collapsed edge')
            a/=n;b/=n;t=a*x+b*y
            require(t>1e-9 and all(a*i+b*j<=t+1.e-8 for i,j in v),'convex CCW enclosing the origin')
            ends.append((a,b,t))
        return ends
    validate(pin);planes=validate(opening)
    near={}
    for j,(a,b,t)in enumerate(planes):
        for i,(x,y)in enumerate(pin):
            r=hypot(x,y)
            if a*x+b*y>t+1.e-8:return dict(state='interference')
            if r<=t+1.e-10:continue
            da=acos(t/r)
            base=atan2(b,a)-atan2(y,x)
            for sign in (-1,1):
                theta=(sign*base-da)%(2*pi)
                if theta>2*pi-1.e-8:theta=0.
                if sign not in near or theta<near[sign][0]:near[sign]=(theta,j,i)
    if not near:return dict(state='free_spin')
    pairs=[near[-1],near[1]]
    return dict(state='engaging',stops_deg=[-degrees(pairs[0][0]),degrees(pairs[1][0])],
                backlash_deg=degrees(sum(x[0]for x in pairs)),contacts=[
                    dict(edge=j,vertex=i) for _,j,i in pairs])

def _pair(case,ctx,link):
    table=key_by_id(case['fits'])
    pid=link['hub'];shaft=link['shaft'];stock=shaft.split('::')[0]
    require(pid!=stock and pid in ctx['parts'] and stock in ctx['parts'],'missing drive members')
    axes=[];dev=ctx['profile']['tolerances']
    for k in ('diameter_fit','flat_fit'):
        fit=table[link[k]]
        require(fit['model']=='pair' and fit['parts']==[pid,stock] and not fit.get('hold'),
                'need consistent hole/shaft pairs')
        a,b=fit['features']
        require([a['part'],b['part']]==[pid,stock] and a['hole'] is True and b['hole'] is False and
                [a['mm'],b['mm']]==fit['values_mm'] and a['axis']==b['axis'] and a['span']==b['span'] and
                a['axis'] in ('X','Y','Z') and a['span'] in ('X','Y','Z') and a['axis']!=a['span'],
                'mating feature disagreement')
        axes.append(a)
    d,f=axes
    require(d['axis']==f['axis'] and d['span']!=f['span'] and d['center']==f['center'],'inconsistent sections')
    a=table[link['diameter_fit']];b=table[link['flat_fit']]
    budgets=[interval(op,ctx['parts'],dev,table,ctx.get('gauging')) for op in (a,b)]
    require(all(budgets),'missing size limits')
    return a,b,budgets

def flat_window(d,w,d0,t,e,o,across,target):
    lo=max(across['first_min_mm'],w+t+e+2*o+1.e-8)
    hi=min(across['first_max_mm'],d-e-t-1.e-8,d0-t-1.e-8)
    if target is not None:
        stop=min(pi/2,asin((w-e)/(d-e))+radians(target/2))
        hi=min(hi,(d-e)*sin(stop)-t)
    return [lo,hi] if lo<=hi+1.e-10 else []

def _compute(case,ctx,link):
    if link.get('profile',{}).get('kind','double_flat')!='double_flat':
        p=link['profile']
        require(p['kind']=='convex_polygon','unsupported profile')
        return dict(nominal=polygon(p['pin_mm'],p['opening_mm']),reason='nominal_polygon_only',
                    status='unknown',model='convex_polygon')
    a,b,(radial,across)=_pair(case,ctx,link)
    d0,d=a['values_mm'];w0,w=b['values_mm']
    cfg=ctx['profile']['tolerances']
    hub,shaft=b['parts']
    t,e=[cfg['stock' if ctx['parts'][k]['stock'] else 'printed'] for k in (hub,shaft)]
    o=cfg['offset']
    require(all(number(v)and v>=0 for v in (t,e,o)) and d-e>w+e>0 and w-e>0,'inconsistent deviations')
    from . import drive_plan
    observation=drive_plan.measured(case,ctx,link)
    floor=case.get('design',{}).get('drive_allowances',{}).get(link['id'])
    if observation or floor:
        def envelope(k):return max(t,(floor or {}).get(k,0),observation[k]['absolute_mm'] if observation else 0)
        table=key_by_id(case['fits'])
        size=envelope('bore')
        t=envelope('opening')
        across=interval(b,ctx['parts'],dict(cfg,printed=t),table)
        radial=interval(a,ctx['parts'],dict(cfg,printed=size),table)
    target=drive_plan.objective(link)
    if target is not None:require(number(target)and 0<target<180,'invalid backlash budget')
    radius=link.get('output_radius_mm')
    if radius is not None:require(number(radius)and radius>0,'positive output radius')
    torque=link.get('torque_Nmm')
    if torque is not None:require(number(torque)and torque>0,'positive nominal torque')
    require(number(link.get('min_overlap_mm')) and link['min_overlap_mm']>0 and
            number(link.get('end_float_mm')) and link['end_float_mm']>=0,'axial retention budget required')
    if 'optimize' in link:
        require(link['optimize']=='minimize_backlash' and number(link.get('increment_mm')) and
                link['increment_mm']>0,'explicit angular objective and owner step required')
    clearance=link.get('working_clearance_mm',0)
    require(number(clearance) and clearance>=0,'invalid working clearance')
    # Gauge projections in the pair budget may contain correlated or feature-specific terms.
    # Do not apply the analytic independent-error envelope to unknown signed errors.
    gauged=any(ctx.get('gauging',{}).get('costs',{}).get(op['id'])for op in (a,b))
    def angle(flat):
        return double_flat(d-e,w-e,flat+t)
    nominal=double_flat(d,w,w0,bore=d0)
    upper=angle(w0)
    lower=double_flat(d+e,w+e,w0-t,offset=o) if w0>t else dict(state='flat_interference')
    record=dict(size_basis='declared total diametral limits, including profile errors',model='double_flat',nominal=nominal,upper=upper,lower=lower,diameter=radial,flats=across,
                max_backlash_deg=target,physical_release=False,torque_qualified=False,
                assumptions='parallel flats, concentric datum with bounded eccentricity, rigid bodies; independent diametral limits')
    if observation:record['observations']=observation
    if nominal['state']=='engaging':
        if radius:record['rim_dead_travel_mm']=radius*radians(nominal['backlash_deg'])
        if torque:record['cae_request']=dict(owner='SimpleCAE',torque_Nmm=torque,
            single_contact_N=torque/nominal['lever_mm'],requires=['bearing faces','contact compliance','hub strength','service cycle'])
    if gauged:return dict(record,status='unknown',reason='requires_signed_profile_data')
    limits=all(number(q.get(k)) for q in (a,b)for k in ('min_mm','max_mm'))
    def fits(op,budget):
        return (budget['low']>=max(0,op.get('min_mm',0))-1.e-8 and
                (op.get('max_mm') is None or budget['high']<=op['max_mm']+1.e-8))
    valid=all(x['state']=='engaging'for x in (nominal,upper,lower)) and fits(a,radial) and fits(b,across)
    radial_ok=radial['low']>=2*clearance-1.e-8
    ok=valid and radial_ok and (target is None or upper['backlash_deg']<=target+1.e-9)
    reason=('fit_or_engagement' if not valid else 'radial_clearance' if not radial_ok else
            'backlash_exceeded' if not ok else 'limits_required' if not limits or target is None else 'bounded')
    record.update(status='blocked' if not ok else 'pass' if reason=='bounded' else 'unknown',reason=reason)
    if limits and fits(a,radial) and radial_ok and nominal['state']=='engaging' and upper['state']=='engaging':
        record['allowed_flat_mm']=flat_window(d,w,d0,t,e,o,across,target)
        lo=max(across['first_min_mm'],w+t+e+2*o+1.e-8)
        if lo<=d-e-t:record['best_limit']=angle(lo)
    return record

def recommend(case,ctx,rows):
    """Optimize only explicitly allowed shared flat widths. No topology or stock changes."""
    from .coordination import graph
    links=graph(case);byfit={x['fit']:x for x in links}
    groups={}
    for row in rows:
        l=row['link'];k=l.get('flat_fit');f=byfit.get(k)
        if not f or not f['auto'] or not l.get('optimize') or not row.get('allowed_flat_mm'):continue
        if row.get('section',{}).get('status','pass')!='pass':continue
        if 'backlash_deg' not in row['upper'] or 'backlash_deg' not in row['nominal']:continue
        if l['optimize']!='minimize_backlash':continue
        groups.setdefault((f['part'],f['name']),[]).append(row)
    jobs=[]
    for (pid,name),choices in groups.items():
        uses={x['fit']for x in links if (x['part'],x['name'])==(pid,name)}
        if uses!={q['link']['flat_fit'] for q in choices}:continue
        if any(m.get('parameter',{}).get('name')==name for m in ctx['parts'][pid].get('manufacturing',[])):continue
        steps={r['link']['increment_mm']for r in choices}
        if len(steps)!=1:continue
        step=steps.pop();require(number(step)and step>0,'positive manufacturing increment')
        ref=byfit[next(iter(uses))]
        start,end=ref['limits_mm']
        lo=max(start,*[q['allowed_flat_mm'][0] for q in choices])
        hi=min(end,*[q['allowed_flat_mm'][1] for q in choices])
        value=round(ceil((lo-1.e-10)/step)*step,9)
        if value<lo-1.e-9 or value>hi+1.e-9 or value>=ref['value_mm']-1.e-9:
            for row in choices:
                row['constraint']=dict(reason='owner_window_empty' if lo>hi+1.e-9 else
                      'no_grid_point' if value>hi+1.e-9 else 'no_smaller_width',lower=lo,upper=hi,increment=step)
            continue
        job=dict(part=pid,name=name,interfaces=sorted(uses),old_mm=ref['value_mm'],new_mm=value,
                 low=lo,high=hi,case_sha256=digest(case),mode='candidate',source='transmissions',
                 reason='minimize_backlash',invalidate=['STEP','fit','drive','motion','load','slice','trial'])
        jobs.append(dict(job,proposal_sha256=digest(job)))
    return jobs

def analyze(case,ctx):
    links=key_by_id(case['dfma']['transmissions'])
    rows=[];findings=[]
    for k,link in links.items():
        members=[link['hub'],link['shaft'].split('::')[0]]
        row=dict(id=k,link=link,status='unknown')
        try:
            from . import drive_plan
            row.update(_compute(case,ctx,link))
            drive_plan.precheck(case,ctx,link,row)
            if ctx['stage']=='check':
                from .drive_section import verify
                proof=verify(case,ctx,link)
                row['section']=proof
                if proof['status']!='pass':
                    row.update(status=max((row['status'],proof['status']),key=STATES.index),reason=proof.get('reason','section_incomplete'))
            elif row['status']=='pass':row.update(status='unknown',reason='verify_after_export')
        except (KeyError,TypeError,ValueError,IndexError,ArithmeticError,OSError) as e:
            row.pop('allowed_flat_mm',None)
            row.update(status='blocked',reason='invalid_drive: '+str(e)[:180])
        rows.append(row)
        findings.append(item('operate',k,row['status'],'drive.contact',
            '传动几何与换向空程。'+row['reason'],'复核两端形位、锁紧、啮合深度与实际回差，承载交工程端复验。',
            parts=members,issue_id='drive/'+k))
    return dict(schema='simplecam.transmissions/1',status=max((x['status']for x in rows),key=STATES.index,default='unknown'),
                checks=rows,findings=findings,proposals=recommend(case,ctx,rows),physical_release=False)
