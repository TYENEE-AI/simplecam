"""Compare print-pose STEP witnesses and actual marked Bambu extrusion. No slicer or device calls."""
import hashlib
import math
import re
from collections import Counter
import numpy as np
from .common import digest,require,key_by_id,item,number,sha,STATES
from .beads import Trace,EMPTY,LABELS,intervals,unsupported,nearest,ray_margins,connectivity
from . import bambu,slicing

LIMITS=('bridge_max_mm','anchor_mm','tool_diameter_mm')
TOL=.05  # positional screening tolerance, mm. Not an allowable error of manufacture.


def settings(case,plate):
    """All applicable limits are intersected; empirical transfers belong to the measurement authority."""
    policy=case.get('deposition',{})
    require(isinstance(policy,dict) and set(policy)<=set(LIMITS)|{'profiles','targets'},'deposition configuration')
    local=case['closure'].get('localcheck',{})
    candidates=[policy,local,case.get('rulebook',{}),case.get('dfma',{}).get('process',{})]
    for row in policy.get('profiles',[]):
        require(set(row)<=set(LIMITS)|{'material','preset_sha256'} and row['material'] and
                isinstance(row['preset_sha256'],str)and len(row['preset_sha256'])==64,'deposition profile scope')
        if row['material'] in plate['materials'] and row['preset_sha256']==digest(plate['preset']):
            candidates.append(row)
    out={}
    for k in LIMITS:
        vals=[q[k]for q in candidates if k in q]
        require(all(number(v) and v>0 for v in vals),'positive '+k)
        if vals:out[k]=(min if k=='bridge_max_mm'else max)(vals)
    return out


def match(model,meshes,nozzle,h):
    """G-code labels and source object IDs differ. Never assign by list order."""
    spans=[a[:,:4].reshape(-1,2)for a in model.values()]
    lo=np.min([s.min(0)for s in spans],axis=0)
    hi=np.max([s.max(0)for s in spans],axis=0)
    options=[]
    for m in meshes:
        a,b=m['bounds_mm']
        if (abs(b[2]-max(model))<=h+.001 and abs(a[2]+h-min(model))<=h+.001 and
            max(abs(np.r_[lo,hi]-np.r_[a[:2],b[:2]]))<=nozzle+TOL):
            options.append(m)
    require(len(options)==1,'ambiguous or displaced object envelope')
    return options[0]


def frame(local,part,member,mesh,root):
    """CAD samples are in the direct print rotation frame, prior to STL rebasing."""
    require(local['sha256']==part['sha256']==member['source_sha256']==sha(root/part['file']) and
            local['rotation']==part['rotation']==member['rotation']and not part['stock'],'STEP or pose changed')
    bounds=local.get('bounds_mm')
    if bounds is None:
        from .geometry import step_shape
        mat=[list(row)+[0]for row in part['rotation']]+[[0,0,0,1]]
        box=step_shape(dict(part,matrix_mm=mat),root).bounding_box()
        bounds=[list(box.min),list(box.max)]
    binary=slicing.snapshot(member['stl'],root)
    require(len(binary)==84+50*mesh['triangles'] and int.from_bytes(binary[80:84],'little')==mesh['triangles'],
            'STL triangle count')
    faces=np.ndarray((mesh['triangles'],3,3),'<f4',binary,96,(50,12,4)).astype(float)
    a=faces.min((0,1));b=faces.max((0,1))
    require(np.isfinite(faces).all() and max(abs(b-a-np.subtract(bounds[1],bounds[0])))<=TOL,'CAD/STL extents')
    transform=np.asarray(mesh['transform'])
    rotation=transform[:3]
    require(np.allclose(rotation[2],[0.,0.,1.],atol=1.e-6),'unsupported plate tilt')
    offset=transform[3]+(a-bounds[0])@rotation
    triangles=faces@rotation+transform[3]
    require(np.allclose([triangles.min((0,1)),triangles.max((0,1))],mesh['bounds_mm'],atol=1.e-4,rtol=0),
            'placement differs')
    return rotation,offset,triangles


def on_surface(triangles,point):
    """Verify a transferred witness on the actual triangle surface before probing G-code."""
    point=np.asarray(point)
    lo,hi=triangles[1:]
    active=((lo<=point+TOL)&(hi>=point-TOL)).all(1)
    a,b,c=triangles[0][active].transpose(1,0,2)-point
    if not len(a):return False
    # Closest point is either on the face interior or on its boundary.
    dot=lambda x,y:np.einsum('ij,ij->i',x,y)
    n=np.cross(b-a,c-a);nn=dot(n,n)
    inside=(nn>1.e-18)&(dot(n,a)**2<=nn*TOL*TOL)
    for x,y in ((a,b),(b,c),(c,a)):
        inside &= dot(n,np.cross(x,y))>=-1.e-14
        d=y-x
        t=np.clip(-dot(x,d)/np.maximum(1.e-18,dot(d,d)),0,1)
        v=x+d*t[:,None]
        if (dot(v,v)<=TOL*TOL).any():return True
    return bool(inside.any())


def support_below(support,z,h,gap):
    if gap is None:return EMPTY
    return support.get(round(z-h-gap,5),EMPTY)


def bridge(source,pose,surfaces,model,support,h,gap,cfg):
    q=pose(source['surface_mm'])
    z=round(source['layer']*h,5)
    row=dict(source,bed_mm=[float(q[0]),float(q[1]),z],status='unknown',path=None)
    if not on_surface(surfaces,q):
        return dict(row,reason='unmatched_surface')
    # Search the layer on which the intended roof starts. A different layer is not proof.
    lines=model.get(z,EMPTY)
    delta,bead=nearest(lines,q[:2])
    if bead is None or delta>TOL:return dict(row,reason='no_bead_at_expected_layer')
    a,b=bead[:2],bead[2:4]
    if math.dist(a,b)<1.e-6:return dict(row,reason='short_chord')
    prev=model.get(round(z-h,5),EMPTY)
    if not len(prev):return dict(row,reason='no_previous_model_layer')
    path=unsupported((a,b),prev,support_below(support,z,h,gap))
    path.update(line=int(bead[6]),kind=LABELS[int(bead[5])],start_mm=a.tolist(),end_mm=b.tolist(),
                width_mm=float(bead[4]),angle_deg=math.degrees(math.atan2(*(b-a)[::-1]))%180,
                bead_distance_mm=delta)
    row['path']=path
    limit=cfg.get('bridge_max_mm');anchor=cfg.get('anchor_mm')
    if support and gap is None:
        path['support_overlap']=None
        return dict(row,reason='unknown_support_separation')
    if path['support_overlap']:return dict(row,reason='supported_region_review_removal')
    if path['kind']!='Bridge':return dict(row,reason='other_extrusion_role')
    if path['span_mm']<=TOL:return dict(row,reason='no_free_span_on_chord')
    if limit and path['span_mm']>limit+1.e-6:return dict(row,status='warning',reason='span_above_declared_limit')
    if anchor and min(path['anchor_mm'])<anchor-1.e-6:
        return dict(row,status='warning',reason='insufficient_backing_on_chord')
    if not limit or not anchor:return dict(row,reason='missing_process_limit')
    if delta>0:return dict(row,reason='nearby_bead_only')
    return dict(row,status='pass',reason='sampled_chord_only')


def section(identity,span,pose,surfaces,model,h,target=None):
    """Count distinct roads crossing an XY gauge or deposited layers through a Z gauge."""
    a,b=pose(span[0]),pose(span[1])
    row=dict(id=identity,bed_span_mm=[a.tolist(),b.tolist()],status='unknown',
             count=None,target=target['id'] if target else None)
    if not all(on_surface(surfaces,q) for q in (a,b)):return dict(row,reason='unmatched_surface')
    length=math.dist(a,b)
    if length<1.e-6:return dict(row,reason='short_section')
    if abs(a[2]-b[2])<1.e-6:
        z=round((math.floor(a[2]/h)+1)*h,5)
        paths=model.get(z,EMPTY)
        coverage=intervals((a[:2],b[:2]),paths)
        # Only transverse centreline crossings can contribute to the road count.
        start=paths[:,:2]-a[:2];d=paths[:,2:4]-paths[:,:2]
        t=(b[:2]-a[:2])/length;n=np.array([-t[1],t[0]])
        denom=d@n
        valid=np.abs(denom)>.7*np.linalg.norm(d,axis=1)
        u=-(start@n)/np.where(valid,denom,1.)
        v=(start+u[:,None]*d)@t
        ix=valid&(u>=0)&(u<=1)&(v>=0)&(v<=length)
        crossing=sorted(v[ix]);count=sum(1 for k,p in enumerate(crossing) if not k or p-crossing[k-1]>.02)
        row.update(count=count,model_width_mm=sum(y-x for x,y in coverage),z_mm=z,
                   source_lines=[int(v)for v in paths[ix,6][:16]],unit='roads')
    elif math.dist(a[:2],b[:2])<1.e-6:
        lo,hi=sorted([a[2],b[2]])
        samples=[round(k*h,5)for k in range(1,math.ceil(hi/h)+2)if lo+1e-7<(k-.5)*h<hi-1e-7]
        if not samples:return dict(row,reason='no_interior_layer_centre')
        occupied=[z for z in samples if nearest(model.get(z,EMPTY),a[:2])[0]<=0]
        row.update(count=len(occupied),sample_layers=len(samples),z_mm=occupied[:16],unit='layers')
    else:return dict(row,reason='oblique_section')
    required=target['min_paths'] if target else 1
    row['minimum']=required
    if row['count']>=required:return dict(row,status='pass',reason='sampled_crossing_count')
    return dict(row,status='blocked'if target else 'warning',reason='missing_required_crossings' if target else 'no_crossing')


def solid_at(triangles,q):
    """Oriented solid angle of the source mesh. Boundary or inconsistent results are indeterminate."""
    a,b,c=(triangles-q).transpose(1,0,2)
    dot=lambda x,y:np.einsum('ij,ij->i',x,y)
    x,y,z=(np.linalg.norm(p,axis=1)for p in (a,b,c))
    den=x*y*z+dot(a,b)*z+dot(b,c)*x+dot(c,a)*y
    turns=abs(float(np.arctan2(dot(a,np.cross(b,c)),den).sum()))/math.tau
    if turns<1.e-5:return False
    if abs(turns-1)<1.e-5:return True
    return None


def cylinder(kind,f,pose,rotation,surfaces,model,support,h):
    """Check an axial section at nominal mid-length. No dimensional inference from line count."""
    q=pose(np.mean(f['ends_mm'],axis=0));u=np.asarray(f['axis'])@rotation
    radius=f['diameter_mm']/2
    row=dict(kind=kind,faces=f['faces'],diameter_mm=f['diameter_mm'],bed_mm=q.tolist(),status='unknown')
    if abs(u[2])>1.-1.e-6:
        dirs=[[math.cos(t),math.sin(t),0.]for t in np.arange(8)*(math.pi/4)]
    elif abs(u[2])<1.e-6:
        dirs=[[-u[1],u[0],0],[u[1],-u[0],0],[0,0,1],[0,0,-1]]
    else:return dict(row,reason='oblique_axis')
    if f['length_mm']<h:return dict(row,reason='short_feature')
    hits=0
    for d in dirs:
        p=q+radius*np.array(d)
        if not on_surface(surfaces,p):return dict(row,reason='unmatched_surface')
        # Sample just inside the material. The model-side floor and ceiling are different layers.
        point=p+np.array(d)*min(.08,radius*.2)*(1 if kind=='bore' else -1)
        z=round((math.floor(point[2]/h)+1)*h,5)
        paths=model.get(z,EMPTY)
        if not d[2]:paths=paths[(paths[:,5]==0)|(paths[:,5]==2)]
        hits+=nearest(paths,point[:2])[0]<=TOL
    z=round((math.floor(q[2]/h)+1)*h,5)
    row.update(contour_samples=len(dirs),contour_hits=hits)
    if kind=='bore':
        # A complete concave cylindrical strip may be an annular recess with a solid centre.
        occupied=None if on_surface(surfaces,q) else solid_at(surfaces[0],q)
        row.update(model_at_center=nearest(model.get(z,EMPTY),q[:2])[0]<=0,
                   support_at_center=nearest(support.get(z,EMPTY),q[:2])[0]<=0,
                   design_at_center=occupied)
        if occupied is None:return dict(row,reason='design_center_ambiguous')
        if 'center_solid'in f and occupied!=f['center_solid']:
            return dict(row,reason='CAD_STL_center_mismatch')
        if occupied:return dict(row,reason='design_center_solid')
        if row['model_at_center']:return dict(row,status='warning',reason='center_occupied_by_model')
        if row['support_at_center']:return dict(row,reason='support_in_bore')
    return dict(row,status='pass'if hits==len(dirs)else 'unknown',reason='contour_sample')


def removal(support,model,triangles,h,gap,diameter):
    """Sample actual support roof beads and test six straight withdrawal rays on the placed material."""
    row=dict(status='unknown',tool_diameter_mm=diameter,top_gap_mm=gap,samples=[],candidates=0,
             checked=0,scope='sampled_straight_tool_clearance')
    if not support:return dict(row,reason='no_support_paths')
    if gap is None:return dict(row,reason='unknown_top_gap')
    hits=[]
    for z,rows in support.items():
        roof=model.get(round(z+gap+h,5))
        if roof is None:continue
        for s in rows[rows[:,5]==4]:
            hits.append((z,s))
    row['candidates']=len(hits)
    if not hits:return dict(row,reason='no_matching_interface_layer')
    for k in np.linspace(0,len(hits)-1,min(len(hits),64),dtype=int):
        row['checked']+=1
        z,s=hits[k]
        p=(s[:2]+s[2:4])/2
        above=round(z+gap+h,5)
        dist,cover=nearest(model[above],p)
        if dist>0:continue
        if any(math.dist(p,t['bed_mm'][:2])<2 for t in row['samples']):continue
        origin=np.array([*p,z-h*.5])
        free=ray_margins(triangles,origin)
        sample=dict(interface_line=int(s[6]),roof_line=int(cover[6]),bed_mm=origin.tolist(),roof_z_mm=above,
                    straight_radius_mm=free,open_rays=[k for k,v in free.items()if v>TOL])
        if diameter:
            sample['tool_rays']=[k for k,v in free.items()if v>diameter/2+TOL]
        row['samples'].append(sample)
        if len(row['samples'])==3:break
    if not row['samples']:return dict(row,reason='no_projected_contact')
    if any(not s.get('tool_rays',s['open_rays'])for s in row['samples']):
        return dict(row,status='warning',reason='six_straight_exits_obstructed')
    return dict(row,reason='release_and_grip_unverified' if diameter else 'tool_size_required')


def region_paths(local,pose,surfaces,model,support,h,diameter):
    """Use owner-provided void centres even when a non-circular hole has no cylinder ID."""
    rows=[]
    for reg in local.get('regions',[]):
        if not reg.get('hole') or 'print_mm' not in reg:continue
        q=pose(reg['print_mm']);z=round((math.floor(q[2]/h)+1)*h,5)
        row=dict(fit_ids=reg['fit_ids'],bed_mm=q.tolist(),layer_z_mm=z,status='unknown',
                 source_faces=reg['faces'],scope='sampled_void_centre')
        rows.append(row)
        samples=reg['samples']
        if not samples or not all(on_surface(surfaces,pose(s['point_mm'])) for s in samples):
            row['reason']='boundary_not_on_mesh'
            continue
        if z not in model or solid_at(surfaces[0],q) is not False:
            row['reason']='unverified_void'
            continue
        distance,bead=nearest(support.get(z,EMPTY),q[:2])
        if distance<=0:
            row.update(reason='support_at_fit',line=int(bead[6]))
            rays=ray_margins(surfaces[0],q)
            row['radius_mm']=rays
            if diameter:
                row['tool_rays']=[k for k,v in rays.items()if v>diameter/2+TOL]
                if not row['tool_rays']:row['status']='warning'
        elif nearest(model[z],q[:2])[0]<=0:
            row.update(reason='bead_at_fit',status='warning')
        else:row.update(status='pass',reason='sample_clear')
    return rows


def part_report(obj,model,support,mesh,member,ctx,local,cfg,targets,gap):
    k=member['id']
    p=ctx['parts'][k];h=ctx['profile']['layer_mm']
    require(abs(local['layer_mm']-h)<1.e-7,'different local layer height')
    r,t,triangles=frame(local,p,member,mesh,ctx['root'])
    pose=lambda v:np.asarray(v)@r+t
    surface=(triangles,triangles.min(1),triangles.max(1))
    bridges=[bridge(s,pose,surface,model,support,h,gap,cfg) for s in local['bridges']['samples']]
    sections=[];features=[]
    probes={axis:local[axis]['span_mm']for axis in 'XYZ' if 'span_mm'in local[axis]}
    for sec in local['sections']:
        if 'span_mm'in sec:
            require(sec['id']not in probes,'section name collision')
            probes[sec['id']]=sec['span_mm']
    for sid,span in probes.items():
        sections.append(section(sid,span,pose,surface,model,h,targets.get(sid)))
    for sid,v in targets.items():
        if sid not in probes:sections.append(dict(id=sid,target=v['id'],status='unknown',reason='section_not_measured'))
    for kind in ('bore','pin'):
        for feature in local.get('features',{}).get(kind+'s',[]):
            features.append(cylinder(kind,feature,pose,r,surface,model,support,h))
    support_map=removal(support,model,triangles,h,gap,cfg.get('tool_diameter_mm'))
    missing=[i for i in range(1,round(max(model)/h)+1)if round(i*h,5)not in model]
    b=local['bridges']
    return dict(id=k,object_label=obj,step_sha256=p['sha256'],stl_sha256=member['stl']['sha256'],
                pose_to_plate=dict(row_rotation=r.tolist(),offset_mm=t.tolist()),missing_model_layers=missing,
                bridges=bridges,bridge_unresolved=b['untested']+b['without_proven_lands'],
                sections=sections,features=features,support=support_map,
                connectivity=connectivity(model,support,h,gap),
                regions=region_paths(local,pose,surface,model,support,h,cfg.get('tool_diameter_mm')))


def trace_plate(plate,ctx,record,local,cfg,targets):
    root=ctx['root'];machine=ctx['profile']
    require(plate['slice']['sha256']==record['slice_sha256'] and plate['input']['sha256']==record['sha256']
        and sha(root/plate['input']['file'])==record['sha256'],'source plate or slice changed')
    require(plate['slice']['scope_sha256']==record['scope_sha256'] and
        record['scope_sha256']==digest(dict(plate=plate['id'],input_sha256=plate['input']['sha256'],
          parts=plate['parts'],machine=machine,preset=plate['preset'],materials=plate['materials'],role='production')),
        'slice binding changed')
    require(len(plate['materials'])==1 and len(record['paths'])==1 and
        record['roundtrip']['max_vertex_error_mm']<=.0001,'single material and bound geometry required')
    require(not any(i['code']not in ('display','trial','removal','path_inset','slicer_warning')for i in record['issues']),
            'incomplete slice preflight')
    jobs=slicing.read_artifact(plate['slice'],root)[3]
    require(len(jobs)==1,'one slice expected')
    _,content=jobs[0]
    path_hash=hashlib.sha256(content).hexdigest()
    require(path_hash==record['paths'][0]['sha256'] and b'; BambuStudio 'in content[:500],'unsupported declaration')
    trace=Trace()
    job=bambu.parse(content,machine,plate['materials'],plate['preset'],trace=trace)
    require(not job['unverified'] and not job['conflicting_fields'] and not job['issues']['mismatch'] and
            not job['issues']['missing'] and not job['out_of_bed'],'unverified path')
    h=machine['layer_mm']
    require(abs(plate['preset']['initial_layer_mm']-h)<1.e-6,'different first layer')
    gaps=re.findall(rb'^; support_top_z_distance\s*=\s*([\d.]+)\s*$',content[:120000],re.M)
    gap=float(gaps[0])if len(gaps)==1 else None
    members=key_by_id(plate['parts']);reports={}
    for obj,model,support in trace.split():
        mesh=match(model,record['meshes'],machine['nozzle_mm'],h)
        k=mesh['part']
        require(k not in reports and k in members and mesh['code']==members[k]['code'],'ambiguous instance')
        require([ctx['parts'][k]['material']]==plate['materials'],'material mismatch')
        if k not in local:
            reports[k]=dict(id=k,object_label=obj,status='unknown',reason='no_local_check')
            continue
        reports[k]=part_report(obj,model,support,mesh,members[k],ctx,local[k],cfg,targets.get(k,{}),gap)
    require(set(reports)==set(members),'missing model paths')
    return dict(id=plate['id'],materials=plate['materials'],limits=cfg,preset_sha256=digest(plate['preset']),
        slice_sha256=record['slice_sha256'],gcode_sha256=path_hash,parts=[reports[k]for k in members])


def summarize(row,findings):
    counts=Counter()
    for part in row['parts']:
        pid=part['id']
        def note(state,kind,detail,action,**values):
            findings.append(item('make',pid,state,'deposition.'+kind,detail,action,parts=[pid],
                                 plate=row['id'],**values))
        if 'reason'in part:
            note('unknown','coverage','缺少同向 STEP 见证。','请为本件启用定向局部检查。')
            continue
        counts['bound_parts']+=1
        missing=part['missing_model_layers']
        counts['missing_model_layers']+=len(missing)
        if missing:note('unknown','coverage',f'有 {len(missing)} 层没有本体路径。','排查悬空特征及支撑层。')
        flow=part['connectivity']
        counts['connected_layers_checked']+=flow['checked']
        counts['connectivity_layers']+=flow['layers']
        for k in ('unsupported_candidates','bridge_review','support_backed','unknown_support'):
            counts[k]+=flow[k]
        note(flow['status'],'connectivity',
             f"抽查 {flow['checked']}/{flow['layers']} 层，首层连通区 {flow['first_islands']}，"
             f"未找到承托 {flow['unsupported_candidates']} 组，桥接待核 {flow['bridge_review']} 组。",
             '按原路径行号查看孤岛、支撑间隙和桥跨锚点。层间投影相交不能证明附着力。')
        for region in part['regions']:
            counts['fit_voids']+=1
            counts['fit_support_hits']+=int(region['reason']=='support_at_fit')
            if region['status']!='pass':
                note(region['status'],'fit_void','配合孔截面复核，'+region['reason']+'。',
                    '复核孔内支撑清理、抓取空间、可达方向与实际配合。',issue_id='/'.join(region['fit_ids']))
        if part['bridges'] or part['bridge_unresolved']:
            counts['bridge_unresolved_geometry']+=part['bridge_unresolved']
            counts['bridge_samples']+=len(part['bridges'])
            mapped=[v['path']for v in part['bridges']if v['path']]
            counts['bridge_path_matches']+=len(mapped)
            counts['bridge_role_matches']+=sum(p['kind']=='Bridge'for p in mapped)
            counts['bridge_with_support']+=sum(p['support_overlap'] is True for p in mapped)
            counts['bridge_role_with_support']+=sum(p['kind']=='Bridge' and p['support_overlap'] is True for p in mapped)
            counts['bridge_backed_both_ends']+=sum(p['kind']=='Bridge' and p['support_overlap'] is False
                and min(p['anchor_mm'])>0 and p['span_mm']>TOL for p in mapped)
            states=[b['status']for b in part['bridges']]
            if part['bridge_unresolved']:states.append('unknown')
            note(max(states,key=STATES.index),'bridge',
                 f"几何候选 {len(part['bridges'])} 处，匹配模型路径 {len(mapped)} 处，另有 {part['bridge_unresolved']} 处几何待核。",
                 '复核实际挤出方向、前层承托和锚固。支撑覆盖处另查拆除，换向后重新切片。')
        s=part['support']
        if s['reason']!='no_support_paths':
            counts['support_parts']+=1
            counts['support_samples']+=len(s['samples'])
            counts['tool_checks']+=sum('tool_rays'in v for v in s['samples'])
            note(s['status'],'support',f"支撑界面抽查 {len(s['samples'])} 处，{s['reason']}。",
                 '核对支撑拆卸顺序、有效工具直径及夹持余量。直线空间不能证明可拆。')
        for v in part['sections']:
            counts['sections']+=1
            counts['sections_with_crossings']+=bool(v.get('count'))
            note(v['status'],'section',f"截面 {v['id']}，命中 {v.get('count')}，{v['reason']}。",
                 '对照源截面、线宽与实际层数。缺证时复切或实测，路径数不能证明强度。',
                 issue_id=v.get('target') or v['id'])
        features=part['features']
        counts['features']+=len(features)
        counts['features_with_contour']+=sum(v['status']=='pass'for v in features)
        counts['design_center_solid']+=sum(v['reason']=='design_center_solid'for v in features)
        counts['support_in_bore']+=sum(v['reason']=='support_in_bore'for v in features)
        if features:
            n=sum(v['status']=='pass'for v in features)
            note(max((v['status']for v in features),key=STATES.index),'feature',
                  f"抽样截面轮廓符合 {n}/{len(features)}。",'复核孔内支撑、顶面及轮廓。配合公差仍由试片和实物验证。')
        for kind in ('bridge','feature'):
            for i,q in enumerate(part[kind+'s']):
                if q['status']=='warning':
                    note('warning',kind,q['reason'],'对照记录内的截面或实际路径复查工艺及设计。',issue_id=kind+str(i))
    row['summary']=dict(counts)
    return counts


def analyze(case,ctx):
    """No positive result is a print permit. Omitted stages remain visible."""
    source=case.get('closure',{}).get('slicing',{})
    state=ctx.get('results',{})
    local=key_by_id(state.get('localcheck',{}).get('parts',[]))
    observed=key_by_id(state.get('slicing',{}).get('plates',[]))
    plates=[];findings=[];total=Counter();targets={}
    for v in key_by_id(case.get('deposition',{}).get('targets',[])).values():
        wanted=targets.setdefault(v['part'],{})
        require(v['part']in ctx['parts']and v['section']not in wanted and type(v['min_paths'])is int
                and v['min_paths']>0 and set(v)=={'part','section','id','min_paths'},'section requirement')
        wanted[v['section']]=v
    for spec in source.get('plates',[]):
        if spec.get('role','production')!='production':continue
        pid=spec['id']; total['plates']+=1
        try:
            plate=dict(spec,preset=spec.get('preset',source.get('preset',{})))
            row=trace_plate(plate,ctx,observed[pid],local,settings(case,plate),targets)
            total.update(summarize(row,findings))
            plates.append(row)
            findings.append(item('make','@plate/'+pid,'pass','deposition.identity','路径对象、网格和盘标识已核。',
                       '更换摆放、工艺或源几何后重新关联。',parts=[t['id']for t in row['parts']]))
        except Exception as e:
            plates.append(dict(id=pid,status='unknown',reason=str(e)[:180],parts=[],materials=spec.get('materials',[])))
            findings.append(item('make','@plate/'+pid,'unknown','deposition.identity',
                '切片几何关联未完成。'+str(e)[:180],'核对原盘、实例绑定、切片语义、材料及打印方向。',
                parts=[t['id']for t in spec.get('parts',[])]))
    covered={t['id']for row in plates for t in row['parts']if 'sections'in t}
    for k in sorted(targets.keys()-covered):
        findings.append(item('make',k,'unknown','deposition.section','缺少指定截面的可用切片。','核对该件的工单和切片。',parts=[k]))
    if not plates and ('deposition'in case or source):
        findings.append(item('make','@deposition','unknown','deposition.coverage','没有可核验的生产盘。','提供已关联的生产盘和同版切片。'))
    return dict(schema='simplecam.deposition/1',findings=findings,plates=plates,summary=dict(total),
                status=max((f['status']for f in findings),key=STATES.index,default='unknown'),
                physical_release=False,print_authorized=False)
