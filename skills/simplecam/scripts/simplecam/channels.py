"""Independent full-stroke lower bounds for declared planar pin fits, in mm.

The hole must exclude an entire swept void. Inside the axial band around that
plate, every bit of material on the other solid must be covered by a declared
pin. Outside the band we retain the original two full face budgets. This is
stronger than trusting the nearest sample or exempting an entire pair.
"""
from collections import defaultdict
from math import dist,sqrt
from .common import require,item,digest,key_by_id,number
from .geometry import vec,volume
from .kinematics import compile_chain,pose,interval_bounds,point,displacement,I
from .witnesses import home
from .fits import interval

EPS=1e-5
AXES='XYZ'


def _index(f):
    j=AXES.index(f['axis'])
    require(0<=j<3 and len(f['axis'])==1 and vec(f['center']),'principal axis and centre required')
    return j


def plane(j,xyz):
    return [v for i,v in enumerate(xyz)if j!=i]


def segment(p,a,b):
    d=[y-x for x,y in zip(a,b)]
    l=sum(v*v for v in d)
    t=max(0,min(1,sum((v-x)*u for v,x,u in zip(p,a,d))/l))if l else 0.
    return dist(p,[x+t*y for x,y in zip(a,d)])


def variation_bound(chain,kin,keys,j,endpoints,pin,available):
    """Bound distance to a moving segment, recursively subdividing inconclusive spans."""
    slider,follower=keys
    assigned={v:a for a in chain.values()for v in a['parts']+a['ports']}
    for key in keys:
        link=assigned.get(key)
        if not link:continue
        require(not link['parent'],'unsupported serial change of frame')
        if link['type'] in ('revolute','lever','slot_rocker'):
            require(all(v==0 for v in plane(j,link['axis'])),'skew rotation')
        elif link['type']=='prismatic':require(link['axis'][j]==0,'axial translation')
        elif link['type']=='orbit':
            parent=chain[link['driver']]
            require(parent['type']=='revolute' and not parent['parent'] and
                    all(v==0 for v in plane(j,parent['axis'])),'skew orbit')
        else:require(link['type']=='fixed','unsupported channel kinematics')
    fixed=slider in assigned and assigned[slider] is assigned.get(follower)
    def distance(frame):
        def mat(k):return frame['transforms'].get(k,frame['port_transforms'].get(k,I))
        x=plane(j,point(mat(follower),pin))
        ends=[plane(j,point(mat(slider),p))for p in endpoints]
        return segment(x,*ends)
    frames=kin['frames']
    require(kin['bound_method']=='total_variation' and len(frames)>=2,'incomplete kinematics')
    initial=max(map(distance,frames))
    if fixed:
        require(initial<EPS,'offset drive centre')
        return dict(method='co_moving',samples=len(frames),max_offset_mm=initial,co_moving=True)
    # A slotted rocker aligns its line of centres to an eccentric with a known circular envelope.
    rocker=assigned.get(slider);driver=assigned.get(follower)
    if (rocker and driver and rocker['type']=='slot_rocker' and driver['type']=='revolute'
        and rocker['driver']==driver['id'] and dist(plane(j,rocker['pin_mm']),plane(j,pin))<1e-8):
        o=plane(j,rocker['origin_mm']);u=plane(j,driver['origin_mm'])
        r=dist(u,plane(j,pin));length=dist(o,u)
        a,b=[plane(j,p)for p in endpoints]
        if length>r and segment(plane(j,pin),a,b)<1e-8 and abs(dist(a,b)-abs(dist(o,a)-dist(o,b)))<1e-10:
            # Segment lies on the positive radial ray only if both endpoints are aligned.
            def line_error(p):
                w=plane(j,pin)
                return dist(p,[s+(t-s)*dist(o,p)/dist(o,w) for s,t in zip(o,w)])
            if max(map(line_error,[a,b]))<1e-8 and dist(o,plane(j,pin))>EPS:
                limit=max(0,min(dist(o,a),dist(o,b))-length+r,length+r-max(dist(o,a),dist(o,b)))
                return dict(method='radial_rocker',samples=len(frames),max_offset_mm=max(initial,limit),
                            co_moving=False)
    require(available>initial,'nominal radial margin exhausted')
    n=len(frames);bound=initial
    def travel(obj,p,bounds):
        if obj not in assigned or not assigned[obj]['active']:return 0
        t=displacement(bounds[obj],p)
        require(number(t),'unbounded relative motion')
        return t
    def refine(left,right,bounds,depth=0):
        nonlocal n,bound
        upper=(distance(left)+distance(right)+travel(follower,pin,bounds)
              +max(travel(slider,p,bounds)for p in endpoints))/2
        if upper<available-EPS:
            bound=max(bound,upper);return
        require(depth<12 and n<100001,'motion interval budget exhausted')
        mid=(left['q']+right['q'])/2
        first=pose(chain,left['q'],left);last=pose(chain,right['q'],right)
        require(first[0]==left and last[0]==right,'pose drift')
        step=pose(chain,mid,left);n+=1
        require(distance(step[0])<available,'intermediate pin displacement')
        refine(left,step[0],interval_bounds(chain,first,step),depth+1)
        refine(step[0],right,interval_bounds(chain,step,last),depth+1)
    require(len(kin['segment_bounds'])==len(frames)-1,'motion segments')
    for x,y,b in zip(frames,frames[1:],kin['segment_bounds']):refine(x,y,b)
    return dict(method='distance_variation',samples=n,max_offset_mm=bound,co_moving=False)


def prism(j,endpoints,diam,band,flat=None):
    """A round, capsule or double-flat profile extruded parallel to the fit axis."""
    import build123d as bd
    a,b=[list(x)for x in endpoints]
    a[j]=b[j]=band[0]
    u=[int(i==j)for i in range(3)]
    L=band[1]-band[0];r=diam/2
    def disk(x):return bd.Solid.make_cylinder(r,L,bd.Plane(origin=tuple(x),z_dir=tuple(u)))
    low=[min(v,w)-r for v,w in zip(a,b)]
    high=[max(v,w)+r for v,w in zip(a,b)]
    low[j],high[j]=band
    def block():return bd.Solid.make_box(*(y-x for x,y in zip(low,high)),bd.Plane(origin=tuple(low)))
    if flat:
        k,w=flat
        require(k!=j and a==b and 0<w<diam,'flat plane mismatch')
        low[k],high[k]=a[k]-w/2,a[k]+w/2
        return disk(a).intersect(block())
    if a==b:return disk(a)
    d=[i for i in range(3)if a[i]!=b[i]]
    require(len(d)==1,'slot axis must be principal')
    k=d[0];low[k],high[k]=sorted((a[k],b[k]))
    return block().fuse(disk(a),disk(b))


def remainder(hole,rest,keys,kin,guard):
    """Check the residual geometry without applying a diameter credit to it."""
    import numpy as np
    from .travel import steps
    from .witnesses import location
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    n=len(kin['frames']);span=np.zeros(n-1)
    bounds=[]
    for key,shape in zip(keys,(hole,rest)):
        box=shape.bounding_box()
        box=np.array([list(box.min),list(box.max)])
        mats=np.array([f['transforms'].get(key,f['port_transforms'].get(key,I))for f in kin['frames']])
        moving=any(key in f['transforms'] or key in f['port_transforms'] for f in kin['frames'])
        span+=steps(key,box,kin,moving)
        bounds.append((mats,shape))
    def gap(i):
        a,b=[s.moved(location(t[i]))for t,s in bounds]
        check=BRepExtrema_DistShapeShape(a.wrapped,b.wrapped)
        require(check.IsDone() and not check.InnerSolution(),'guard overlap')
        return check.Value()
    # Skip interior knots where the preceding distance proves several intervals.
    low=float('inf');i=0;calls=0
    while i<n-1:
        room=gap(i)-guard-EPS;calls+=1
        require(room>0,'residual geometry inside full face budget')
        if room<=span[i]:
            limit=(room+gap(i+1)-guard-EPS-span[i])/2;calls+=1
            require(limit>0,'off-axis interval not certified')
            i+=1
        else:
            while i<n-1 and room>span[i]:
                room-=span[i];i+=1
            limit=room
        low=min(limit,low)
    return dict(calls=calls,lower_mm=float(low))


def coverage(hole,pins,voids,allowed,j,band,keys,kin,guard):
    import build123d as bd
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    box=pins.bounding_box()
    lo=[v-1 for v in box.min];hi=[v+1 for v in box.max]
    lo[j],hi[j]=band
    region=bd.Solid.make_box(*(b-a for a,b in zip(lo,hi)),bd.Plane(origin=tuple(lo)))
    for shape in [*voids,*allowed]:require(shape.is_valid and shape.volume>0,'feature solid')
    intrusion=sum(volume(hole,s)for s in voids)
    require(intrusion<1e-7,'hole does not contain full declared void')
    require(all(volume(pins,s)>1e-4 for s in allowed),'no pin material in channel')
    # Subtract the permitted extrusions from the axial guard. Extra pins or nearby
    # shoulders in this band must not inherit the smaller diameter uncertainty.
    for s in allowed:
        cut=BRepAlgoAPI_Cut(region.wrapped,s.wrapped)
        require(cut.IsDone() and not cut.Shape().IsNull(),'guard cut failed')
        region=bd.Compound(cut.Shape())
        require(region.is_valid and region.volume>0,'invalid residual guard')
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    common=BRepAlgoAPI_Common(pins.wrapped,region.wrapped)
    require(common.IsDone() and not common.Shape().IsNull(),'guard common failed')
    rest=bd.Compound(common.Shape())
    require(rest.is_valid,'invalid off-axis geometry')
    result=dict(blocked_void_mm3=intrusion,outside_profile_mm3=rest.volume,band_mm=band)
    if rest.solids():result['remainder']=remainder(hole,rest,keys,kin,guard)
    return result


def allowance(case,ctx,motion,row,keys,j):
    dev=ctx['profile']['tolerances']
    cfg=ctx['travel']['assumptions']
    detail={};cost=row['required_mm']+row['relative_offset_mm']
    for key in keys:
        ident=motion['splits'].get(key,{}).get('part',key)
        terms=motion['parts'][key]
        require(not terms['missing'],'unknown error term')
        values=dict(terms['terms_mm'])
        op=dict(terms=values)
        size=dev['stock' if ctx['parts'][ident]['stock']else 'printed']
        require(number(size) and size>=0,'diameter tolerance')
        custom=cfg.get('parts',{}).get(key,{})
        # Explicit surface, warp, measurement and positional error terms are never halved.
        if 'surface_mm' not in custom:
            values['surface']=size/2
        else:values['surface']=max(size/2,values['surface'])
        if terms.get('cae_bound_mm') and terms.get('deflection_input_mm') is None:
            try:
                from .fieldbound import projected
                d=projected(case,ctx,ident,AXES[j])
                require(number(d['transverse_mm']) and d['transverse_mm']>=0,'field data')
                values['deflection']=d['transverse_mm']
                op['field']=d
            except Exception as exc:op['fallback']=str(exc)[:160]
        cost+=sum(values.values());detail[key]=op
    return cost,detail


def assess(case,ctx,group,channels,cache,*,shared_scenario=False):
    mid,h,p=group
    motion=key_by_id(ctx['travel']['motions'])[mid]
    kin=ctx['kinematics']
    km=key_by_id(kin['motions'])[mid]
    cfg=case['codesign']['kinematics']
    spec=key_by_id(cfg['motions'])[mid]
    require(digest(km)==motion['input_sha256'] and digest(spec)==km['relationships_sha256'],'changed motion')
    chain=compile_chain(spec,key_by_id([dict(v,id=v['key'])for v in kin.get('ports',[])]),
                        kin['candidates'],ctx['parts'],cfg.get('axis_tolerance_mm',.02))
    row,=[v for v in motion['pairs']if set(v['parts'])=={h,p}]
    require(row['classification'] in ('bounded','budget_exhausted','between_samples')and not row['hit'],
            'unresolved nominal geometry')
    owner_a,hole=home(h,ctx,motion,cache)
    owner_b,pins=home(p,ctx,motion,cache)
    table=key_by_id(case['fits'])
    j=_index(table[channels[0]['fit']]['features'][0])
    radial_cost,detail=allowance(case,ctx,motion,row,(h,p),j)
    b=hole.bounding_box()
    guard=row['required_mm']+row['budget_mm']+sum(max(0,x['field']['resultant_mm']-
        x['field']['original_nodal_mm'])for x in detail.values()if 'field'in x)
    band=[tuple(b.min)[j]-guard-.001,tuple(b.max)[j]+guard+.001]
    # Only material inside these pin extrusions can receive a local displacement
    # bound. The residual solid and both ends keep the full load allowance.
    if 'field'in detail[p] and p==owner_b:
        from .fieldbound import projected
        pinspec=[table[ch['fit']]['features'][1] for ch in channels]
        box=[[fn(t['center'][i]+sign*(t['mm']/2+2*EPS) for t in pinspec) if i!=j else band[n]
              for i in range(3)] for n,(fn,sign)in enumerate(((min,-1),(max,1)))]
        try:
            local=projected(case,ctx,p,AXES[j],region_mm=box)
            value=local['transverse_mm']
            prior=detail[p]['terms']['deflection']
            require(number(value)and 0<=value<=prior,'invalid local field')
            radial_cost+=value-prior
            detail[p].update(local=local,region_mm=box)
            detail[p]['terms']['deflection']=value
        except Exception as exc:detail[p]['local_fallback']=str(exc)[:120]
    pitch=[];limits=[]
    for link in table.values():
        if link['model']!='pitch' or not set(link.get('uses',[])).intersection(ch['fit'] for ch in channels):continue
        require(not link.get('hold') and not link.get('requires_profile'),'linked pitch on hold')
        require(all(not table[v].get('hold') and not table[v].get('requires_profile') for v in link['uses']),
                'dependent fit on hold')
        limits.append(number(link.get('min_mm')) and number(link.get('max_mm')))
        iv=interval(link,ctx['parts'],ctx['profile']['tolerances'],table,ctx.get('gauging'))
        require(iv and iv['low']>0 and iv['low']>=iv['min_allowed_mm'] and
                (iv['max_allowed_mm'] is None or iv['high']<=iv['max_allowed_mm']),'linked pitch not feasible')
        require(link['id'] in plan_pitch(case),'pitch datum not specified')
        pitch.append(link['id'])
    # Floating symmetric datum alone does not establish correlated errors.
    # Add pitch and axis offset. Show the shared-error scenario separately.
    require(len(pitch)<=1,'interacting pitch constraints need a joint model')
    pitch_extra=ctx['profile']['tolerances']['printed'] if pitch else 0.
    if pitch:
        pitch_extra+=ctx.get('gauging',{}).get('chains',{}).get(pitch[0],{}).get('pitch',0.)/2
    if shared_scenario:
        require(pitch,'no linked pitch')
        pitch_extra=max(0.,pitch_extra-row['relative_offset_mm'])
    radial_cost+=pitch_extra
    voids=[];allowed=[];measurements=[];margins=[]
    for channel in channels:
        op=table[channel['fit']]
        require(op['parts']==[owner_a,owner_b] and not op.get('hold') and
                not op.get('requires_profile'),'fit membership or hold')
        a,b=op['features']
        require(_index(a)==_index(b)==j and a['hole'] and not b['hole'] and
            op['values_mm']==[a['mm'],b['mm']] and a['mm']>b['mm']>0,'fit definition')
        ends=channel.get('ends_mm',[a['center']]*2)
        require(len(ends)==2 and all(map(vec,ends))and segment(plane(j,a['center']),*(plane(j,x)for x in ends))<EPS,
                'endpoints do not span hole centre')
        require(channel.get('size_basis')=='centred_total','unsigned size model')
        gap=(a['mm']-b['mm'])/2
        hole_flat=pin_flat=None
        ids=[op['id']]
        if channel.get('flats'):
            flat=table[channel['flats']]
            a2,b2=flat['features']
            k=AXES.index(a2['span'])
            require(flat['parts']==op['parts'] and not flat.get('requires_profile') and a2['span']==b2['span'] and
                    a2['center']==a['center'] and b2['center']==b['center'] and
                    flat['values_mm']==[a2['mm'],b2['mm']] and _index(a2)==_index(b2)==j and
                    a2['hole'] and not b2['hole'] and not flat.get('hold'),'flat centre or datum mismatch')
            hole_flat=(k,a2['mm']);pin_flat=(k,b2['mm'])
            gap=min(gap,(a2['mm']-b2['mm'])/2)
            ids.append(flat['id'])
        for fid in ids:
            f=table[fid];iv=interval(f,ctx['parts'],ctx['profile']['tolerances'],table,ctx.get('gauging'))
            require(iv and iv['low']>0 and iv['low']>=iv['min_allowed_mm'] and
                    (iv['max_allowed_mm'] is None or iv['high']<=iv['max_allowed_mm']),'fit interval outside bounds')
            constraint=case['design'].get('interface_sources',{}).get(fid,{})
            if number(constraint.get('max_mm')):
                require(iv['high']<=constraint['max_mm'],'declared maximum play exceeded')
            if number(constraint.get('min_mm')):
                require(iv['low']>=constraint['min_mm'],'declared minimum clearance not met')
            limits.append(number(f.get('min_mm')) and number(f.get('max_mm')))
        void_band=band
        if channel.get('blind') is True:
            # Planar motion leaves every axial coordinate unchanged. Beyond the
            # pin's expanded range retain full face errors, including both ends.
            pb=pins.bounding_box()
            void_band=[max(band[0],tuple(pb.min)[j]-guard-.001),
                       min(band[1],tuple(pb.max)[j]+guard+.001)]
            require(void_band[1]>void_band[0],'blind depth out of range')
        voids.append(prism(j,ends,a['mm']-2*EPS,void_band,
            (hole_flat[0],hole_flat[1]-2*EPS)if hole_flat else None))
        allowed.append(prism(j,[b['center']]*2,b['mm']+2*EPS,band,
            (pin_flat[0],pin_flat[1]+2*EPS)if pin_flat else None))
        measured=max(sum(ctx.get('gauging',{}).get('costs',{}).get(i,[]))for i in ids)/2
        spare=gap-radial_cost-measured-2*EPS
        require(spare>0,'insufficient radial margin')
        statement=variation_bound(chain,km,(h,p),j,ends,b['center'],spare)
        require(not hole_flat or statement['co_moving'],'double-flat phase not locked')
        margins.append(spare-statement['max_offset_mm'])
        measurements.append(dict(fits=ids,nominal_radial_mm=gap,interval=statement,void_band_mm=void_band,
                                 gauge_radial_increment_mm=measured))
    proof=coverage(hole,pins,voids,allowed,j,band,(h,p),km,guard)
    other=min(.001,proof.get('remainder',{}).get('lower_mm',.001))
    require(min(margins)>0,'nonpositive channel margin')
    return dict(original=row['classification'],original_residual_mm=row['residual_mm'],method='guarded_profile',
        geometric_tolerance_mm=EPS,terms=detail,profile_budget_mm=radial_cost,profiles=measurements,
        coverage=proof,radial_lower_mm=min(margins),outside_lower_mm=other,pitch=pitch,pitch_extra_mm=pitch_extra,
        lower_mm=min(min(margins),other),functional_limits_complete=all(limits),
        status='bounded',physical_release=False)


def plan_pitch(case):
    return case['design'].get('floating_pitch',[])


def audit(case,ctx,plan):
    table=key_by_id(case.get('fits',[]));groups=defaultdict(list)
    for ch in plan['intent_source'].get('channels',[]):
        a,b=table[ch['fit']]['parts']
        groups[ch['motion'],a,ch.get('pin',b)].append(ch)
    from .sections import probe
    required={fid for ch in plan['intent_source'].get('channels',[]) for fid in (ch['fit'],ch.get('flats')) if fid}
    findings=list(probe(dict(fits=[table[fid] for fid in sorted(required)]),ctx))
    probes={r['target']:r['status'] for r in findings}
    results=[];caches=defaultdict(dict)
    for key,channels in groups.items():
        mid,h,p=key
        ids=[c['fit']for c in channels]
        out=dict(motion=mid,parts=[h,p],fits=ids)
        try:
            require(all(probes[fid]=='pass' for ch in channels for fid in
                        (ch['fit'],ch.get('flats')) if fid),'STEP section not independently verified')
            out.update(assess(case,ctx,key,channels,caches[mid]))
            state='pass' if out['functional_limits_complete'] else 'warning'
            msg='当前条件下全段防卡余量为正。' if state=='pass' else '防卡余量为正，松侧或其他功能限值不完整。'
        except Exception as exc:
            state='unknown';msg=str(exc)[:220] or type(exc).__name__
            out.update(status='unresolved',reason=msg)
            if any(op['model']=='pitch' and set(op.get('uses',[])).intersection(ids) for op in table.values()):
                try:
                    alt=assess(case,ctx,key,channels,caches[mid],shared_scenario=True)
                    out['sensitivity_only']=dict(assumption='pitch and centre offset fully correlated',
                        radial_lower_mm=alt['radial_lower_mm'],pitch=alt['pitch'],physical_release=False)
                except Exception as sensitivity_error:
                    out['sensitivity_unresolved']=str(sensitivity_error)[:140]
        findings.append(item('operate',mid,state,'intent.channel',msg,
            '核对形位、松侧上限、相位、传扭、保持及样件。',parts=table[ids[0]]['parts'],pair=[h,p],fits=ids))
        results.append(out)
    return findings,results
