"""Tight-side bounds for a fixed loaded through-bore and a rigid axial slider."""
from copy import deepcopy
import math
import numpy as np

from . import fieldbound, fits, kinematics, travel
from .channels import EPS, prism
from .common import STATES, digest, item, key_by_id, number, require
from .geometry import step_shape, volume, vec


def _radial_floor(x):
    """Bound r² on a positive-Jacobian quadratic tetrahedron, without sampling.

    A product of two quadratic Bernstein basis functions is a degree-four
    basis function times a multinomial ratio. For each equal multi-index,
    average all dot products with the corresponding positive weights.
    """
    nodes = [(i,i) for i in range(4)] + list(fieldbound.EDGES)
    coeff = {}
    for i,a in enumerate(nodes):
        for j,b in enumerate(nodes):
            key = tuple(sorted(a+b))
            w = (1 if i<4 else 2)*(1 if j<4 else 2)
            val,total = coeff.get(key,(0.,0))
            coeff[key] = val+w*np.einsum('ij,ij->i',x[:,i],x[:,j]),total+w
    return math.sqrt(max(0.,min(float(v.min())/w for v,w in coeff.values())))


def _tube(center,radius,mesh_mm,span):
    """Full axial ray. A separating plane excludes only unreachable cells."""
    def select(x,u,j,maximum):
        require(x[:,:,j].min()>=span[0]-mesh_mm-EPS and x[:,:,j].max()<=span[1]+mesh_mm+EPS,
                'axial mesh exceeds STEP allowance')
        xy = np.delete(x-np.asarray(center),j,axis=2)
        n = xy.mean(axis=1)
        n /= np.maximum(1.e-10,np.linalg.norm(n,axis=1))[:,None]
        # For any point in a far tetrahedron, ||x + t*u|| >= n.x - max||u||.
        # Include the complete control net of every other tetrahedron.
        mask = np.einsum('nki,ni->nk',xy,n).min(axis=1) <= radius+maximum+EPS
        require(mask.any(),'no mesh around guide')
        floor = _radial_floor(xy[mask])
        require(floor+mesh_mm+EPS>=radius,'bore discretisation exceeds mesh allowance')
        return u[mask],dict(radius_mm=radius,omitted_elements=int((~mask).sum()),
                            radial_floor_mm=floor,mesh_allowance_mm=mesh_mm)
    return select


def _cylinder(shape,f,j):
    """Find one continuous circular STEP wall at the declared feature."""
    import build123d as bd
    matches=[]
    for face in shape.faces():
        if face.geom_type!=bd.GeomType.CYLINDER:continue
        axis=face.axis_of_rotation
        if abs(abs(tuple(axis.direction)[j])-1)>1.e-10:continue
        offset=axis.position-bd.Vector(*f['center'])
        if math.hypot(*(x for i,x in enumerate(offset) if i!=j))>EPS:continue
        bb=face.bounding_box()
        a,b=tuple(bb.min)[j],tuple(bb.max)[j]
        r=f['mm']/2
        if (a<f['center'][j]<b and abs(face.radius-r)<EPS and
            abs(face.area-2*math.pi*r*(b-a))<EPS*max(1,face.area)):
            matches.append((a,b))
    require(len(matches)==1,'need one complete circular wall at guide datum')
    return matches[0]


def _coverage(hole,pin,a,b,j,shift,guard):
    """Project all stroke positions back onto the shaft, with axial guard."""
    import build123d as bd
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    wall=_cylinder(hole,a,j)
    shaft=_cylinder(pin,b,j)
    require(shaft[0]+shift[1]+guard<wall[0] and shaft[1]+shift[0]-guard>wall[1],
            'full guide engagement not proved throughout stroke')
    bb=hole.bounding_box()
    low,high=tuple(bb.min)[j],tuple(bb.max)[j]
    empty=prism(j,[a['center']]*2,a['mm']-2*EPS,[low-1,high+1])
    intrusion=volume(hole,empty)
    require(intrusion<1.e-8,'additional material in the through-bore')
    # At any q, shaft material outside this slab stays farther than the full
    # global guard from *all* housing material, including shoulders and ends.
    band=[low-shift[1]-guard,high-shift[0]+guard]
    box=pin.bounding_box()
    lo=[x-1 for x in box.min];hi=[x+1 for x in box.max]
    lo[j],hi[j]=band
    slab=bd.Solid.make_box(*(y-x for x,y in zip(lo,hi)),bd.Plane(origin=tuple(lo)))
    allowed=prism(j,[b['center']]*2,b['mm']+2*EPS,band)
    cut=BRepAlgoAPI_Cut(slab.wrapped,allowed.wrapped)
    require(cut.IsDone() and not cut.Shape().IsNull(),'shaft guard cut failed')
    residual=bd.Compound(cut.Shape())
    require(residual.is_valid and residual.volume>0,'invalid shaft guard')
    extra=volume(pin,residual)
    require(extra<1.e-8,'shoulder or other off-axis material enters protected stroke')
    return dict(bore_span_mm=wall,shaft_span_mm=shaft,shaft_band_mm=band,
                blocked_void_mm3=intrusion,outside_profile_mm3=extra,axial_guard_mm=guard)


def _motion(case,ctx,mid,h,p,j):
    kin=ctx['kinematics'];cfg=case['codesign']['kinematics']
    spec=key_by_id(cfg['motions'])[mid]
    km=key_by_id(kin['motions'])[mid]
    motion=key_by_id(ctx['travel']['motions'])[mid]
    ports=key_by_id([dict(port,id=port['key']) for port in kin.get('ports',[])])
    solved,chain=kinematics.solve(spec,ports,kin['candidates'],ctx['parts'],cfg.get('axis_tolerance_mm',.02))
    require(solved=={k:v for k,v in km.items() if k!='roles'} and
            digest(km)==motion['input_sha256'],'motion evidence changed')
    links=[x for x in chain if p in x['parts']]
    require(len(links)==1 and h not in km['parts'] and spec['unit']=='mm','fixed guide and one slider required')
    link=links[0]
    require(link['type']=='prismatic' and not link['parent'] and not link['driver']
            and 'table' not in link and all(v==0 for i,v in enumerate(link['axis']) if i!=j)
            and not any(x['part'] in (h,p) for x in motion.get('splits',{}).values()),
            'only a direct axial translation of whole instances is supported')
    shift=sorted(f['transforms'][p][j][3] for f in (km['frames'][0],km['frames'][-1]))
    require(shift[0]<shift[1],'zero stroke')
    row,=[r for r in motion['pairs'] if set(r['parts'])=={h,p}]
    require(not row['hit'] and row['classification'] in ('bounded','budget_exhausted','between_samples'),
            'nominal collision or unresolved travel inputs')
    return shift,motion,row


def _terms(case,ctx,motion,row,shapes,h,p,op):
    from .calibration import apply
    cfg=deepcopy(case['codesign']['travel'])
    if ctx.get('calibration',{}).get('overrides'):
        apply(cfg,ctx['profile'],ctx['calibration'])
    require(cfg==ctx['travel']['assumptions'],'changed travel settings')
    dev=ctx['profile']['tolerances']
    offset=cfg.get('relative_offset_mm',dev.get('offset'))
    require(number(offset) and offset>=0 and offset==row['relative_offset_mm']
            and travel.length(cfg.get('minimum_mm',0))==row['required_mm'],'changed or missing running allowance')
    terms={}
    for k in (h,p):
        b=shapes[k].bounding_box()
        err=travel.uncertainty(k,ctx['parts'][k],np.array([list(b.min),list(b.max)]),cfg,ctx)
        require(not err['missing'] and err==motion['parts'][k],'missing or stale member terms')
        terms[k]=err['terms_mm']
    require(h in cfg.get('require_deflection',[]) and
            'deflection_mm' not in cfg.get('parts',{}).get(h,{}) and
            p not in ctx['coupling']['deformation_mm'] and
            not any(x['part']==p for x in case['codesign']['coupling']['checks']),
            'expected a field-bound guide and an unloaded slider')
    gauge=ctx.get('gauging',{})
    measured=max(travel.length(row.get('gauge_radial_increment_mm',0)),
                 sum(map(travel.length,gauge.get('costs',{}).get(op['id'],[])))/2)
    total=sum(sum(v.values())for v in terms.values())+offset+row.get('gauge_radial_increment_mm',0)
    require(abs(total-row['budget_mm'])<1.e-8 and measured>=0,'travel budget mismatch')
    cost=sum(sum(v.values())for v in terms.values())-terms[h]['deflection']+measured+offset
    return cost,terms,measured


def _check(case,ctx,fit,mid):
    table=key_by_id(case['fits'])
    op=table[fit]
    require(op['kind']=='slide' and op['model']=='pair' and not op.get('hold') and not op.get('requires_profile')
            and not any(f['model']=='pitch' and fit in f['uses'] for f in table.values()),
            'expected an independent sliding fit')
    h,p=op['parts']
    a,b=op['features']
    j='XYZ'.index(a['axis'])
    require(len(a['axis'])==1 and b['axis']==a['axis'] and a['hole'] and not b['hole']
            and [a['part'],b['part']]==[h,p] and op['values_mm']==[a['mm'],b['mm']]
            and a['mm']>b['mm']>0 and vec(a['center']) and vec(b['center'])
            and all(a['center'][i]==b['center'][i] for i in range(3)if i!=j),'coaxial cylinder pair required')
    require(ctx['parts']==key_by_id(case['parts']) and
            op['source_hashes']=={k:ctx['parts'][k]['sha256'] for k in [h,p]},'fit sources changed')
    from .obligations import load_requests, _load_result
    checks=key_by_id(case['codesign']['coupling']['checks'])
    for req in load_requests(case):
        if req['part']!=h:continue
        cid=req['id']
        status,reason=_load_result(req,checks.get(cid),ctx['parts'][h],ctx['coupling']['checks'].get(cid,{}))
        require(status=='pass','load requirement: '+reason)
    require(all(ctx['coupling']['checks'][k]['status']=='pass' for k,v in checks.items()
                if v['part']==h),'all selected stiffness checks need qualified evidence')
    dev=ctx['profile']['tolerances']
    iv=fits.interval(op,ctx['parts'],dev,table,ctx.get('gauging'))
    require(number(op.get('min_mm')) and number(op.get('max_mm')) and
            iv['low']>=op['min_mm']>=0 and iv['high']<=op['max_mm'],'unloaded fit limits unresolved')
    shift,motion,row=_motion(case,ctx,mid,h,p,j)
    shapes={k:step_shape(ctx['parts'][k],ctx['root'])for k in [h,p]}
    require(all(len(s.solids())==1 for s in shapes.values()),'single solid per instance required')
    cost,terms,measured=_terms(case,ctx,motion,row,shapes,h,p,op)
    box=shapes[h].bounding_box()
    window=_tube(a['center'],a['mm']/2,terms[h]['mesh'],[tuple(box.min)[j],tuple(box.max)[j]])
    field=fieldbound._project(case,ctx,h,a['axis'],None,window=window)
    minimum=max(row['required_mm'],op['min_mm']/2)
    guard=cost+minimum+field['resultant_mm']+.001
    proof=_coverage(shapes[h],shapes[p],a,b,j,shift,guard)
    gap=(a['mm']-b['mm'])/2
    lower=gap-cost-field['transverse_mm']-2*EPS
    return dict(parts=[h,p],source_hashes=op['source_hashes'],fit_sha256=digest(op),axis=a['axis'],
        center_mm=a['center'],stroke_mm=shift,motion_sha256=motion['input_sha256'],
        nominal_radial_mm=gap,nonlocal_budget_mm=cost,minimum_radial_mm=minimum,
        radial_clearance_mm=lower,radial_lower_mm=lower-minimum,unloaded_interval=iv,
        original=row['classification'],terms=terms,gauge_radial_increment_mm=measured,
        coverage=proof,field=field,status='pass' if lower>minimum else 'warning')


def analyze(case,ctx):
    """A new conditional lower bound. Never replace global travel or contact evidence."""
    spec=case.get('dfma',{}).get('loaded',[])
    checks=[];rows=[];seen=set()
    active=dict(ctx,**{k:v for k,v in ctx.get('results',{}).items()
                      if k in ('travel','kinematics','coupling','calibration')})
    if not isinstance(spec,list) or not spec:spec=[{}]
    for entry in spec:
        fit=mid='?'
        try:
            require(isinstance(entry,dict) and set(entry)=={'fit','motion'},'only fit and motion are accepted')
            fit,mid=entry['fit'],entry['motion']
            require(all(isinstance(v,str) and v for v in (fit,mid)) and (fit,mid) not in seen,
                    'invalid or duplicate guide')
            seen.add((fit,mid))
            require(ctx['stage']=='check','await STEP, motion and solved fields')
            out=_check(case,active,fit,mid)
            msg=f"全行程防卡净余量 {out['radial_lower_mm']:.6g} mm。"
        except Exception as exc:
            msg=str(exc)[:210] or type(exc).__name__
            out=dict(status='unknown',reason=msg)
        checks.append(dict(out,fit=fit,motion=mid,physical_release=False))
        rows.append(item('operate',str(fit),out['status'],'loaded.guide',msg,
                         '检查功能面、轴向行程和工况证据。松侧、接触力与实物需另核。',
                         motion=mid,parts=out.get('parts',[])))
    return dict(schema='simplecam.loaded/1',checks=checks,findings=rows,
                status=max((r['status'] for r in rows),key=STATES.index),physical_release=False)
