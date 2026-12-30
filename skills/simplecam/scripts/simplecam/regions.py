"""STEP witnesses in print coordinates. Face ordinals are local to a single artifact."""
import math
import numpy as np
from .common import require, number
from .geometry import vec
from .print_features import critical_section


def refine(row,axis,pitch,hit):
    """Recheck a missed chord using local normals, never borrowing a nearby wall."""
    from OCP.IntCurveSurface import IntCurveSurface_Out
    unit=np.eye(3)
    centre=np.mean(row['span_mm'],axis=0)
    def pair(p):
        return [hit(p,unit[axis]*s,IntCurveSurface_Out) for s in (-1,1)]
    original=pair(centre)
    result=dict(status='unknown',attempted=0,matched=0,centre_matched=False)
    if not all(original):return dict(result,reason='ambiguous_original_pair')
    faces=result['faces']=sorted(x['face']for x in original)
    if faces[0]==faces[1]:return dict(result,reason='same_face')
    # Try the original point first. Tangential offsets only give supplementary evidence.
    points=[centre]+[centre+unit[j]*s*.20*pitch[j] for j in range(3)if j!=axis for s in (-1,1)]
    for i,p in enumerate(points):
        hits=original if i==0 else pair(p)
        if not all(hits) or sorted(x['face']for x in hits)!=faces:continue
        # A curved surface normal generally misses the centre of the original
        # chord. Iterate the bisector through that exact point, still requiring
        # critical_section to certify BOTH first exits on the original faces.
        directions=[side['normal']for side in hits]
        if not i:
            pair_hits=hits
            for _ in range(8):
                n=np.asarray([v['normal']for v in pair_hits])
                d=np.sign(n[:,axis])@n
                if np.linalg.norm(d)<1.e-8:break
                d=d/np.linalg.norm(d)
                if abs(d[axis])<.8 or any(abs(d@u)>.99999999999 for u in directions):break
                directions.append(d.tolist())
                pair_hits=[hit(p,d*s,IntCurveSurface_Out)for s in (-1,1)]
                if not all(pair_hits) or sorted(x['face']for x in pair_hits)!=faces:break
        for direction in directions:
            result['attempted']+=1
            spec=dict(point_mm=p.tolist(),direction=direction,minimum_mm=row['screen_mm'])
            q=critical_section(spec,unit,hit)
            if q['status']=='unknown' or sorted(q['faces'])!=faces:continue
            result['matched']+=1
            if not i:result['centre_matched']=True
            if 'sample' not in result or q['thickness_mm']<result['sample']['thickness_mm']:
                result['sample']=q
            break
    if not result['centre_matched']:
        # Endpoint rays can diagnose a thin local wall but never promote a
        # shifted measurement to verification of the original centre.
        for side in original:
            v=np.asarray(side['normal'])
            p=np.asarray(side['point_mm'])
            seed=p+v*np.sign(v@(centre-p))*min(.01,math.dist(centre,p)/2)
            q=critical_section(dict(point_mm=seed.tolist(),direction=v.tolist(),
                                    minimum_mm=row['screen_mm']),unit,hit)
            if q['status']=='unknown' or sorted(q['faces'])!=faces:continue
            if min(math.dist(p,u) for u in q['span_mm'])>1.e-5:continue
            result['matched']+=1
            result['endpoint_matched']=True
            if 'sample' not in result or q['thickness_mm']<result['sample']['thickness_mm']:
                result['sample']=dict(q,at='original_endpoint')
    if result['matched'] and result['sample']['status']=='blocked':
        result.update(status='warning',reason='sample_below_screen')
    elif result['centre_matched']:result.update(status='pass',reason='same_faces_at_centre')
    else:result['reason']='missing_normal_pair_at_centre'
    return result


def coverage(result,hit):
    summary=dict(axes=3,initial_unresolved=0,refined=0,unresolved=0,below_screen=0,
                 omitted_oblique=0,omitted_nonparallel=0,scope='local_chords_only')
    for i,k in enumerate('XYZ'):
        row=result[k]
        summary['omitted_oblique']+=row['oblique']
        summary['omitted_nonparallel']+=row['nonparallel']
        status=row.get('normal_check',{}).get('status','unknown')
        if status=='unknown':
            summary['initial_unresolved']+=1
            if 'span_mm' in row:
                try:q=refine(row,i,result['grid_pitch_mm'],hit)
                except Exception as exc:q=dict(status='unknown',reason=str(exc)[:150])
                row['refinement']=q
                summary['refined']+=int(q.get('centre_matched',False))
                status=q['status']
        summary['unresolved']+=int(status=='unknown')
        summary['below_screen']+=int(status in ('warning','blocked'))
    summary['confidence']='incomplete' if summary['unresolved'] else 'sampled'
    return summary


def _recover(centre,d,axis,hole,radii,trace):
    """Accept only one material interval or one shared entry seam, never a deeper sleeve."""
    eps=1.e-6
    if not trace or not radii or max(radii)-min(radii)>eps:return None
    def candidate(p,v):
        material,events=trace(p,v)
        if material is not False or not events:return None
        groups=[]
        for distance,transition,face in events:
            if face<0 or not transition or distance<=eps:return None
            if groups and abs(groups[-1][0]-distance)<=eps:
                if groups[-1][1]!=transition or face in groups[-1][2]:return None
                groups[-1][2].add(face)
            else:
                if transition!=('out' if len(groups)%2 else 'in'):return None
                groups.append((distance,transition,{face}))
        if len(groups)<2 or len(groups)%2:return None
        k=0 if hole else 1
        radius,_,faces=groups[k]
        if abs(radius-radii[0])>.008:return None
        if any(abs(t-radii[0])<=.008 for j,(t,_,_) in enumerate(groups) if j!=k):return None
        return radius,faces,events
    main=candidate(centre,d)
    if not main or len(main[1])!=(2 if hole else 1):return None
    if not hole and len(main[2])>2:
        # A second concentric ring on *both* sides is not a unique outside
        # profile. Unrelated distant bodies on one side do not form a sleeve.
        opposite=candidate(centre,-d)
        if opposite and any(abs(u-v)<=.008 for u,s,_ in main[2][2:]if s=='out'
                             for v,t,_ in opposite[2][2:]if t=='out'):return None
    # The two angular neighbours of a seam must land on the two specific
    # constituent faces. Repeat on either side axially to reject isolated edges.
    side=np.cross(axis,d)
    a=math.radians(.01)
    for dz in (0.,-.01,.01):
        p=centre+axis*dz
        q=candidate(p,d) if dz else main
        if not q or q[1]!=main[1]:return None
        nearby=set()
        for sign in (-1,1):
            q=candidate(p,math.cos(a)*d+math.sin(a)*side*sign)
            if not q or len(q[1])!=1:return None
            nearby.update(q[1])
        if nearby!=main[1]:return None
    r,faces,events=main
    return dict(distance_mm=r,point_mm=(centre+r*d).tolist(),face=min(faces),
                witness=dict(method='shared_entry' if hole else 'hollow_exit',
                             faces=sorted(faces),events=events,neighbours=8,centre_in_material=False))


def regions(part,features,hit,trace=None):
    """Trace declared pairs into actual STEP faces. No shape fitting or assumption of roundness."""
    from OCP.IntCurveSurface import IntCurveSurface_In, IntCurveSurface_Out
    groups={};output=[]
    for fit,f in features:
        key=fit['id']
        if not (vec(f.get('center')) and type(f.get('hole'))is bool and
                f.get('axis') in ('X','Y','Z') and f.get('span') in ('X','Y','Z') and
                f['span']!=f['axis'] and number(f.get('mm')) and f['mm']>0):
            output.append(dict(fit_ids=[key],status='unknown',reason='incomplete_region'))
            continue
        tag=(tuple(f['center']),f['axis'],f['hole'])
        groups.setdefault(tag,[]).append((fit,f))
    for (origin,axis,hole),items in groups.items():
        ids=sorted(set(fit['id']for fit,_ in items))
        profile=any(fit.get('requires_profile')for fit,_ in items)
        row=dict(fit_ids=ids,profile_required=profile,assembly_mm=origin,axis=axis,hole=hole,
                 status='unknown',confidence='unverified',samples=[],faces=[])
        output.append(row)
        try:
            m=np.asarray(part['matrix_mm'],float)
            require(m.shape==(4,4) and np.isfinite(m).all() and np.allclose(m[3],[0,0,0,1]) and
                np.allclose(m[:3,:3].T@m[:3,:3],np.eye(3),atol=1e-8,rtol=0) and
                np.linalg.det(m[:3,:3])>0,'missing rigid placement')
            rot=np.asarray(part['rotation'])@m[:3,:3].T
            centre=rot@(origin-m[:3,3])
            row.update(print_mm=centre.tolist(),print_axis=rot[:, 'XYZ'.index(axis)].tolist())
            radial=np.delete(np.eye(3),'XYZ'.index(axis),axis=0)
            test={}
            for fit,f in items:
                j=0 if np.argmax(radial[0])=='XYZ'.index(f['span'])else 4
                for a in (j,j+8):test.setdefault(a,[]).append((fit['id'],f['mm']/2))
            angles=list(range(16)) if profile else sorted(test)
            missing=0;off=set();faces=set()
            for i in angles:
                theta=i*math.tau/16
                d=rot@(math.cos(theta)*radial[0]+math.sin(theta)*radial[1])
                q=hit(centre,d,IntCurveSurface_In if hole else IntCurveSurface_Out)
                if not q:
                    q=_recover(centre,d,np.asarray(row['print_axis']),hole,
                               [r for _,r in test.get(i,[])],trace)
                if not q:
                    missing+=1
                    continue
                faces.add(q['face'])
                off.update(k for k,r in test.get(i,[])if abs(q['distance_mm']-r)>.008)
                row['samples'].append(dict(angle_deg=i*22.5,face=q['face'],point_mm=q['point_mm'],
                                           radius_mm=q['distance_mm']))
                if 'witness' in q:
                    row['samples'][-1]['witness']=q['witness']
                    faces.update(q['witness']['faces'])
            row.update(faces=sorted(faces),requested=len(angles),unresolved=missing,
                       unmatched=sorted(off),confidence='partial' if off or missing else 'sampled')
            if missing or off:row['reason']='boundary_unresolved'
            elif profile:row['reason']='sampled_profile_requires_mate'
            else:row.update(status='pass',reason='declared_spans_only')
        except Exception as exc:row['reason']=str(exc)[:150]
    return output
