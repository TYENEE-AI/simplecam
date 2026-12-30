"""Pairwise operational clearance under bounded errors, with a between-sample screen.

Upper bounds on possible closure are additive, never statistical. Mesh results
describe nominal geometry. Only a full bound can exclude a segment on that mesh.
"""
from itertools import combinations,product
from math import pi, sin, radians
import numpy as np
import manifold3d as md

from .common import require, item, number, digest, STATES
from .envelope import build, bounds, separate, rigid
from .geometry import vec


def length(v):
    require(number(v) and v>=0, 'non-negative finite uncertainty required')
    return v


def corners(box):
    return np.array(list(product(*box.T)))


def radius(box,centre,axis=None):
    require(vec(centre), 'pivot point')
    r=corners(box)-centre
    if axis is not None:
        require(vec(axis) and abs(np.linalg.norm(axis)-1)<1.e-8,'unit axis')
        a=np.asarray(axis)/np.linalg.norm(axis)
        r-=np.outer(r@a,a)
    return float(np.linalg.norm(r,axis=1).max())


def uncertainty(key,p,box,cfg,ctx):
    dev=ctx["profile"].get("tolerances",{})
    custom=cfg.get('parts',{}).get(key,{})
    errs={}
    missing=[]
    # A ±diameter only maps to ±radius under an explicitly centred error model.
    if 'surface_mm' in custom:
        errs['surface']=length(custom['surface_mm'])
    else:
        dim=dev.get('stock' if p['stock'] else 'printed')
        if dim is None:
            missing.append('size')
        else:
            size=length(dim)/2
            if cfg.get('size_model')!='centred_diameter':
                size=max(size,length(dim if p['stock'] else dev.get('face',dim)))
            errs['surface']=size
    for name in ('runout_mm','position_mm','warp_mm'):
        errs[name]=length(custom.get(name,0))
    errs['mesh']=length(cfg.get('mesh_allowance_mm',0))
    for name in ('backlash_deg','tilt_deg'):
        angle=length(custom.get(name,0))
        if angle:
            r=radius(box,custom['pivot_mm'],custom.get('axis') if name=='backlash_deg' else None)
            errs[name]=2*r*sin(min(pi,radians(angle))*.5)
    cae=ctx.get("coupling",{}).get("deformation_mm",{}).get(p["id"])
    direct=custom.get("deflection_mm")
    if direct is None and cae is None and p['id'] in cfg.get('require_deflection',[]):
        missing.append('CAE')
    errs['deflection']=max([length(v) for v in (cae,direct) if v is not None] or [0])
    return dict(total_mm=sum(errs.values()),terms_mm=errs,missing=missing,
                cae_bound_mm=cae,deflection_input_mm=direct)


def steps(key,box,motion,is_moving):
    n=len(motion['frames'])-1
    if not is_moving:return np.zeros(n)
    vals=motion.get('segment_bounds',[])
    if not vals:return None
    require(len(vals)==n, 'segment coverage')
    spans=[]
    for row in vals:
        d=row.get(key)
        if d is None:return None
        a=length(d['angle_rad'])
        spans.append(length(d['translation_mm'])+(a*radius(box,d['origin_mm'],d.get('axis')) if a else 0.))
    return np.asarray(spans)


def body(key,s,owner,motion,ctx,cfg,virtual=False):
    box=bounds(s)
    field='port_transforms' if virtual else 'transforms'
    frames=motion['frames']
    moving=any(key in f.get(field,{}) for f in frames)
    if moving:
        mats=np.array([rigid(f[field][key])for f in frames])
    else:
        mats=np.tile(np.eye(4),(len(frames),1,1))
    mid=mats[:,:3,:3]@box.mean(axis=0)+mats[:,:3,3]
    half=abs(mats[:,:3,:3])@((box[1]-box[0])/2)
    free=np.ones(3,dtype=bool)
    if moving:
        free[:]=False
        # Exact invariant coordinates for a single principal axis. Do not infer
        # invariance from coincident endpoints or a nearly zero sampled delta.
        for joint in ctx['kinematics'].get('joints',[]):
            if joint.get('motion')!=motion['id'] or joint.get('parent'):continue
            if key not in joint['parts']+joint.get('ports',[]):continue
            axis=joint.get('axis')
            if vec(axis) and joint['type'] in ('revolute','slot_rocker','lever'):
                free=np.array([all(axis[j]==0 for j in range(3) if j!=i) for i in range(3)])
            if vec(axis) and joint['type']=='prismatic':
                free=np.array(axis)==0
    return dict(key=key,owner=owner,model=s,mats=mats,moving=moving,low=mid-half,high=mid+half,
                free=free,box=box,
                errors=uncertainty(key,ctx['parts'][owner],box,cfg,ctx),
                bound=steps(key,box,motion,moving),cache={})


def at(obj,j):
    if not obj['moving']:return obj['model']
    if obj.get('transient'):return obj['model'].transform(obj['mats'][j,:3])
    if j not in obj['cache']:
        obj['cache'][j]=obj['model'].transform(obj['mats'][j,:3])
    return obj['cache'][j]


def evaluate_pair(a,b,frames,offset,minimum,checks,lockstep,total_variation=False,port_link=False,pending=None,gauge=0.):
    # World AABB separation is a lower bound. Where it does not decide the
    # budget, replace it with the mesh distance and test positive common volume.
    bounds_known=a['bound'] is not None and b['bound'] is not None
    span=a['bound']+b['bound'] if bounds_known else None
    budget=offset+a['errors']['total_mm']+b['errors']['total_mm']+length(gauge)
    threshold=budget+minimum
    test_cap=max(1.,threshold+.02+(min(2.,float(max(span))) if bounds_known else 0))
    common=a['free']&b['free']
    slab=0.
    if any(common):
        u,v=a['box'][:,common],b['box'][:,common]
        slab=float(np.linalg.norm(np.maximum(0,np.maximum(u[0]-v[1],v[0]-u[1]))))
    axis=np.maximum(a['low']-b['high'],b['low']-a['high'])
    box_gap=np.linalg.norm(np.maximum(axis,0),axis=1)
    gaps=np.minimum(box_gap,test_cap)
    hit=None
    ids=np.flatnonzero(box_gap<=test_cap)
    # Only the same kinematic link may use invariant internal clearances.
    if (lockstep or port_link) and len(ids):ids=ids[:1]
    for j in ids:
        j=int(j)
        pa,pb=at(a,j),at(b,j)
        checks['distance']+=1
        gap=float(pa.min_gap(pb,test_cap))
        require(number(gap) and gap>=0 and pa.status()==pb.status()==md.Error.NoError,'mesh distance')
        gaps[j]=min(gap,test_cap)
        if np.max(axis[j])<0:
            checks['common']+=1
            overlap=pa^pb
            require(overlap.status()==md.Error.NoError,'mesh Boolean')
            v=float(overlap.volume())
            require(number(v),'mesh volume')
            if v>1.e-7:
                gaps[j]=0.
                if not hit or v>hit['common_mm3']:
                    hit=dict(index=j,q=frames[j]['q'],common_mm3=v)
    if (lockstep or port_link) and len(ids):gaps[:]=gaps[ids[0]]
    idx=int(gaps.argmin())
    raw=float(gaps[idx])
    margin=raw-threshold
    row=dict(parts=[a['key'],b['key']],members=sorted({a['owner'],b['owner']}),
             at_q=frames[idx]['q'],nominal_gap_mm=raw,capped=raw>=test_cap,
             required_mm=minimum,budget_mm=budget,relative_offset_mm=offset,
             residual_mm=margin,hit=hit,rigid_group=lockstep,linked_shaft=port_link,
             invariant_slab_mm=slab,segments=len(gaps)-1)
    if gauge:row['gauge_radial_increment_mm']=gauge
    if lockstep or port_link:
        lower=gaps[:-1]
    elif bounds_known:
        # Each endpoint independently implies an all-segment lower bound.
        lower=np.maximum(gaps[1:],gaps[:-1])-span
        if total_variation:
            # For any intermediate q, distance lost since the first sample
            # plus distance lost from the other end <= combined path length.
            lower=np.maximum(lower,(gaps[1:]+gaps[:-1]-span)/2)
        lower=np.maximum(lower,slab)
    else:lower=None
    if lower is not None:
        n=int(lower.argmin())
        row.update(interval_lower_mm=float(lower[n]-threshold),
                   worst_interval=[frames[n]['q'],frames[n+1]['q']],
                   unresolved_segments=int((lower<=threshold).sum()))
    else:
        row.update(interval_lower_mm=None,unresolved_segments=len(frames)-1)
    if hit:
        classification='nominal_intersection'
    elif lockstep:
        classification='rigid_interface'
    elif a['errors']['missing'] or b['errors']['missing']:
        classification='missing_inputs'
    elif margin<=0:
        classification='budget_exhausted'
    elif row['unresolved_segments']:
        classification='between_samples'
    else:
        classification='bounded'
    row['classification']=classification
    if pending is not None and classification=='between_samples':
        ids=range(len(frames)-1) if lower is None else np.flatnonzero(lower<=threshold)
        for i in ids:
            lo,hi=frames[i]['q'],frames[i+1]['q']
            q=lo+(hi-lo)/2
            if lo<q<hi:pending.add(q)
    deformation=a['errors']['terms_mm']['deflection']+b['errors']['terms_mm']['deflection']
    row.update(before_deflection_mm=margin+deformation,deflection_mm=deformation)
    return row


def refine(motion,rows,pending,bodies,ctx,cfg,ports,stats):
    """Re-solve the same mechanism, inserting only unresolved segment midpoints."""
    from .kinematics import solve
    depth=cfg.get('refine_levels',0)
    cap=cfg.get('refine_samples',10001)
    require(type(depth) is int and 0<=depth<=12 and type(cap) is int and 2<=cap<=100001,
            'invalid refinement budget')
    track=dict(rounds=[],stop='disabled' if not depth else 'level_limit',pair_poses=0)
    if not depth:return track
    frames=motion['frames']
    for level in range(depth):
        selected=[i for i,r in enumerate(rows) if r['classification']=='between_samples']
        if not selected:track['stop']='resolved';break
        if not pending:track['stop']='precision_limit';break
        if len(pending)+len(frames)>cap:track['stop']='sample_limit';break
        kin=ctx['kinematics']
        run=ctx['motion_inputs']
        spec=next(m for m in run['motions'] if m['id']==motion['id'])
        require(digest(spec)==motion['relationships_sha256'],'changed kinematic inputs')
        grid={f['q'] for f in frames}|pending
        pending.clear()
        finer,_=solve(dict(spec,samples=2,extra=sorted(grid)),ports,kin['candidates'],ctx['parts'],
                      run.get('axis_tolerance_mm',.02))
        by_q={f['q']:f for f in finer['frames']}
        require(len(grid)==len(by_q) and all(by_q[f['q']]==f for f in frames),
                'refined motion differs at existing positions, review joint phase')
        frames=finer['frames']
        keys={k for i in selected for k in rows[i]['parts']}
        refined={}
        for k in sorted(keys):
            old=bodies[k]
            ob=body(k,old['model'],old['owner'],finer,ctx,cfg,k!=old['owner'])
            ob['transient']=True
            refined[k]=ob
        for i in selected:
            r=rows[i]
            a,b=(refined[k] for k in r['parts'])
            new=evaluate_pair(a,b,frames,r['relative_offset_mm'],r['required_mm'],stats,
                              False,True,pending=pending,gauge=r.get('gauge_radial_increment_mm',0.))
            new['refinement_level']=level+1
            new['initial']=r.get('initial') or {k:r[k] for k in (
                'classification','residual_mm','interval_lower_mm','worst_interval','unresolved_segments')}
            rows[i]=new
        track['pair_poses']+=len(selected)*len(frames)
        left=sum(r['classification']=='between_samples' for r in rows)
        track['rounds'].append(dict(samples=len(frames),checked=len(selected),unresolved=left,
                                    grid_sha256=digest(sorted(grid))))
        if not left:track['stop']='resolved';break
    return track


def run_motion(motion,models,ctx,cfg,ports):
    mid=motion['id']
    frames=motion['frames']
    require(len(frames)>=2 and all(number(f['q'])for f in frames),'motion samples')
    physical=set(models)
    moving=set().union(*(f['transforms'] for f in frames))
    require(moving and moving<=physical,'missing moving solid')
    require(moving==set(motion['parts']), 'kinematic member coverage')
    shafts=set().union(*(f.get('port_transforms',{})for f in frames))
    objects=dict(models)
    cuts={}
    owners={}
    for key in sorted(shafts):
        port=ports[key]
        host=port['part']
        require(key not in objects and host in physical,'ambiguous port key')
        shaft,shell,row=separate(objects[host],port)
        objects[key]=shaft;objects[host]=shell
        row.update(part=host,interface_sha256=port.get('interface_sha256'))
        cuts[key]=row
        owners[key]=host
    bodies={k:body(k,s,owners.get(k,k),motion,ctx,cfg,k in owners) for k,s in objects.items()}
    links={}
    for j in ctx['kinematics'].get('joints',[]):
        if j.get('motion')!=mid:continue
        for k in j['parts']+j.get('ports',[]):links[k]=j['id']
    dev=ctx['profile'].get('tolerances',{})
    offset=cfg.get('relative_offset_mm',dev.get('offset'))
    stats=dict(distance=0,common=0)
    rows=[];counts={};ignored=0
    pending=set()
    extra={tuple(x['parts']):x['radial_delta_mm']for x in ctx.get('gauging',{}).get('pairs',[])}
    for a,b in combinations(bodies.values(),2):
        if not a['moving'] and not b['moving']:continue
        # The split boundary belongs to a single stock assembly, not a running fit.
        if a['owner']==b['owner'] and (a['key']==a['owner'] or b['key']==b['owner']):
            ignored+=1
            continue
        lock=(a['key'] in links and links.get(b['key'])==links[a['key']]
              and np.allclose(a['mats'],b['mats'],rtol=0,atol=1e-9))
        is_port=lock and (a['key'] in owners or b['key'] in owners)
        row=evaluate_pair(a,b,frames,length(offset if offset is not None else 0),length(cfg.get('minimum_mm',0)),
                          stats,lock and not is_port,motion.get("bound_method")=="total_variation",is_port,pending,
                          gauge=extra.get(tuple(sorted((a['owner'],b['owner']))),0.))
        if lock and row['hit']:
            confirm_joint(a,b,row,ctx)
        if offset is None and row['classification'] not in ('nominal_intersection','rigid_interface'):
            row['classification']='missing_inputs'
        rows.append(row)
    require(rows,'no moving pairs')
    for ob in bodies.values():ob['cache'].clear()
    track=refine(motion,rows,pending,bodies,ctx,cfg,ports,stats)
    for row in rows:counts[row['classification']]=counts.get(row['classification'],0)+1
    scenarios=[]
    for entry in cfg.get("sensitivity",[]):
        # Extra nonnegative uncertainties share the same trajectories; do not
        # re-use the sweep for any change to a nominal model or joint path.
        errors={}
        for key,terms in entry['parts'].items():
            require(key in bodies and set(terms)<={'runout_mm','backlash_deg','pivot_mm','axis','tilt_deg','position_mm','warp_mm'},
                    'unknown sensitivity term')
            x=bodies[key]
            cfg2=dict(parts={key:dict(terms,surface_mm=0)})
            dev=uncertainty(key,ctx['parts'][x['owner']],x['box'],cfg2,dict(ctx,coupling={}))
            errors[key]=dev['total_mm']
        pairs=[]
        for r in rows:
            if r['rigid_group']:continue
            loss=sum(errors.get(k,0)for k in r['parts'])
            if not loss:continue
            remaining=r['residual_mm']-loss
            lower=r['interval_lower_mm']
            pairs.append(dict(parts=r['parts'],residual_mm=remaining,extra_mm=loss,
                              crossed=r['residual_mm']>0 and remaining<=0,
                              interval_mm=None if lower is None else lower-loss))
        scenarios.append(dict(id=entry['id'],losses=errors,affected=len(pairs),
                              newly_exhausted=sum(x['crossed'] for x in pairs),pairs=pairs))
    return dict(id=mid,unit=motion.get('unit'),range=motion['range'],samples=len(frames),splits=cuts,
                sensitivity=scenarios,refinement=track,
                assembly_internal_splits=ignored,parts={k:v['errors']for k,v in bodies.items()},
                counts=counts,checks=stats,pair_poses=len(rows)*len(frames),pairs=rows,
                input_sha256=digest(motion))


def confirm_joint(a,b,row,ctx):
    """Only a constant relative pose permits this single exact reference check.

    Use whole source instances, including a port's housing. Zero intersection of
    the supersets also excludes the mesh candidate from the two subsets.
    """
    from .geometry import step_shape,volume
    owners=row['members']
    if len(owners)!=2 or any(not ctx['parts'][p].get('file')for p in owners):return
    try:
        val=volume(*(step_shape(ctx['parts'][p],ctx['root'])for p in owners))
        row['reference_common_mm3']=val
        if val<1.e-8:
            row['classification']='mesh_only_contact'
            return
        # Thread envelopes are not physical threads. Require an independently
        # bound insertion report AND matching static volume. They stay unverified.
        ref=ctx.get('threads',{}).get(frozenset(owners))
        if (ref and val>0 and abs(ref['static_mm3']-val)<1.e-4
                and abs(row['hit']['common_mm3']-val)<max(1.e-4,.005*val)):
            row['classification']='nominal_thread'
            row['thread_step']=ref['step']
    except Exception as exc:
        row['reference_error']=str(exc)[:150]


def threads(case,parts):
    from .assembly import sequence,verify_report
    assembly=case.get("assembly",{})
    evidence=assembly.get("evidence")
    if not evidence:return {}
    try:
        steps=assembly["moves"]
        if verify_report(evidence,parts,steps,list(sequence(steps,parts))):return {}
        return {frozenset([r["moving"],r["obstacle"]]):r for r in evidence["contacts"]
                if r["kind"]=="nominal_thread" and r["moving"] in steps[r["step"]-1]["ids"]
                and steps[r["step"]-1]["method"]=="thread"}
    except (KeyError,ValueError,TypeError,IndexError):
        return {}


def analyze(case,ctx):
    cfg=case['codesign']['travel']
    kin=ctx['kinematics']
    ctx=dict(ctx,threads=threads(case,ctx["parts"]),motion_inputs=case['codesign'].get('kinematics',{}))
    require(kin.get('motions'),'provide a resolved motion')
    require(cfg.get('size_model','face') in ('face','centred_diameter'),'size_model')
    findings=[]
    obj={};info={}
    cache=ctx.get('model_cache',{})
    ports={x['key']:x for x in kin.get('ports',[])}
    require(set(cfg.get('parts',{}))<=set(ctx['parts'])|set(ports),'unknown uncertainty member')
    require(set(cfg.get('require_deflection',[]))<=set(ctx['parts']),'unknown deflection member')
    display=[]
    for key,p in ctx['parts'].items():
        if p.get('display_only'):
            display.append(key)
            continue
        try:
            obj[key],info[key]=build(p,ctx['root'],cache)
        except Exception as exc:
            findings.append(item('operate',key,'unknown','travel.geometry',str(exc)[:220],
                                 '重导单一闭合实体，检查绑定与网格精度。',parts=[key]))
    out=[]
    for m in kin['motions']:
        try:
            r=run_motion(m,obj,ctx,cfg,ports)
        except Exception as exc:
            findings.append(item('operate',m['id'],'unknown','travel.input',
                                 (type(exc).__name__+' '+str(exc))[:300],'核对动作、几何、轴分区和误差来源。',parts=m.get('parts',[])))
            continue
        out.append(r)
        for x in r['pairs']:
            cls=x['classification']
            if cls in ('bounded','rigid_interface'):continue
            state,action={
                'mesh_only_contact':('warning','同动实体零位 STEP 求交为空。核对接触面和装配后的预紧。'),
                'nominal_thread':('unknown','螺纹包络与独立装入记录一致。核实实物螺纹、咬合与锁紧扭矩。'),
                'between_samples':('unknown','细化最差区间，或补充更紧的连续运动上界。'),
                'missing_inputs':('unknown','补充误差、相对偏位和相关工况的变形界。'),
                'budget_exhausted':('blocked' if cfg.get('enforce_budget') is True else 'warning',
                                    '检查配合性质。先调整避让、导向或公差分配，回查实测与载荷。'),
                'nominal_intersection':('blocked','检查冲突处实体，回改运动副、连接或避让空间。')
            }[cls]
            findings.append(item('operate',m['id'],state,'travel.'+cls,
                f"{' / '.join(x['parts'])}，采样最小余量 {x['residual_mm']:.4g} mm。",action,
                parts=x['members'],pair=x['parts'],witness=x.get('hit'),interval=x.get('worst_interval')))
        if not any(x['target']==m['id'] for x in findings):
            findings.append(item('operate',m['id'],'pass','travel.bounded',
                '按指定输入，参与运动的相对运动对在全段保留余量。','另核载荷、接触面与实物偏差。',parts=m['parts']))
    return dict(schema='simplecam.travel/1',status=max((x['status'] for x in findings),key=STATES.index,default='unknown'),
                motions=out,meshes=info,display_only=display,findings=findings,assumptions=cfg,
                scope='Nominal mesh. Positive lower bounds apply only on this mesh under the stated envelopes. Rigid interfaces, internal cut planes and fixed pairs require separate checks.')
