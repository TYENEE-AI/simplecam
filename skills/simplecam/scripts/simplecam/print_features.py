"""Local geometric witnesses in the declared STEP print frame; no machine defaults."""
import math

from .common import number, require
from .geometry import vec


def footprint(model,z,cfg):
    """Bed area uses analytic faces, the stability screen uses their sampled convex hull."""
    import build123d as bd
    from scipy.spatial import ConvexHull
    solid=model.solids()[0]
    com=list(solid.center(bd.CenterOf.MASS))
    sample=[]
    area=0.
    faces=0
    for face in solid.faces():
        if face.geom_type!=bd.GeomType.PLANE or face.normal_at().Z>-.9999999:
            continue
        box=face.bounding_box()
        if max(abs(box.min.Z-z),abs(box.max.Z-z))>1e-5:
            continue
        area+=float(face.area)
        faces+=1
        verts,_=face.tessellate(.002,.06)
        sample.extend((p.X,p.Y) for p in verts)
    result=dict(faces=faces,area_mm2=area,com_mm=com,margin_mm=None,tilt_deg=None,
                status='unknown',reason='no_planar_patch')
    if area==0:
        if cfg.get('direct_bed') is True:result.update(status='blocked')
        return result
    # Half-space slacks are positive inside the hull. Outside, report a signed
    # violated plane bound, not the distance to a possibly distant corner.
    if len(sample)<3:
        result['reason']='degenerate_contact'
        return result
    hull=ConvexHull(sample)
    slacks=-(hull.equations[:,:2]@com[:2]+hull.equations[:,2])
    nearest=int(slacks.argmin())
    margin=float(slacks[nearest])
    result.update(margin_mm=margin,tilt_deg=math.degrees(math.atan2(margin,com[2]-z)),
                  limiting_edge_mm=[list(sample[i]) for i in hull.simplices[nearest]],
                  status='pass',reason='sampled_static_projection')
    if area+1e-6<cfg.get('min_bed_mm2',0):
        result.update(status='blocked' if cfg.get('direct_bed') else 'warning',reason='contact_area')
    elif margin<=cfg.get('min_tip_margin_mm',0)+1e-6:
        result.update(status='warning',reason='marginal_projection')
    return result


def critical_section(section,rotation,hit):
    """Measure from a declared interior point outwards; an oblique chord is not a wall."""
    from OCP.IntCurveSurface import IntCurveSurface_Out
    def turn(v):
        return [sum(x*y for x,y in zip(row,v)) for row in rotation]
    require(vec(section['point_mm']) and vec(section['direction']),'critical section vectors')
    point=turn(section['point_mm'])
    d=turn(section['direction'])
    length=math.hypot(*d)
    require(length>0 and number(section['minimum_mm']) and section['minimum_mm']>0,'section tolerance')
    ends=[];faces=[]
    for sign in (-1,1):
        unit=[sign*v/length for v in d]
        side=hit(point,unit,IntCurveSurface_Out)
        if side is None or abs(sum(x*y for x,y in zip(unit,side['normal'])))<.999999:
            return dict(status='unknown',reason='interior_point_and_two_normal_exits_required')
        ends.append(side['point_mm'])
        faces.append(side.get('face'))
    width=math.dist(*ends)
    return dict(status='blocked' if width+1e-6<section['minimum_mm'] else 'pass',
                span_mm=ends,faces=faces,thickness_mm=width,margin_mm=width-section['minimum_mm'])


def bridges(flats,z,h,hit,anchor,limit):
    """Adjacent-layer B-rep section. A candidate needs a connected roof and two actual lands."""
    from OCP.IntCurveSurface import IntCurveSurface_In, IntCurveSurface_Out
    count=min(48,len(flats))
    spans=[]
    for k in range(count):
        i,j,layer,height,prev,xy=flats[k*len(flats)//count]
        before=xy+[z+(layer-.5)*h]
        after=xy+[z+(layer+.5)*h]
        for axis in (0,1):
            ends=[]
            for sign in (-1,1):
                d=[sign if n==axis else 0 for n in range(3)]
                start=hit(before,d,IntCurveSurface_In)
                roof=hit(after,d,IntCurveSurface_Out)
                if not start or not roof or not start['land_mm']:break
                overlap=min(start['land_mm'],roof['distance_mm']-start['distance_mm'])
                if overlap<max(anchor,1e-6)-1.e-8:break
                ends.append((start['point_mm'],overlap))
            if len(ends)==2:
                span=math.dist(ends[0][0],ends[1][0])
                spans.append(dict(layer=layer+1,axis='XY'[axis],surface_mm=xy+[height],
                    endpoints_mm=[t[0]for t in ends],anchor_mm=[t[1]for t in ends],span_mm=span,
                    above_limit=None if limit is None else span>limit+1.e-6))
    # Prefer the shorter supported direction for each sampled location.
    selected={}
    for v in sorted(spans,key=lambda r:r['span_mm']):
        selected.setdefault(tuple(v['surface_mm']),v)
    return dict(flat_starts=len(flats),tested=count,limit_mm=limit,anchor_min_mm=anchor,
                with_two_lands=len(selected),without_proven_lands=count-len(selected),
                untested=len(flats)-count,over_limit=None if limit is None else
                sum(v['above_limit']for v in selected.values()),samples=list(selected.values()))


def probe_tool(model,probe,diameter,reach):
    """Capsule clearance from a cavity sample to the exterior, straight paths only."""
    import build123d as bd
    p=probe['void_mm']
    gaps={}
    for key in probe['open_rays']:
        end=p.copy()
        end['XYZ'.index(key[1])]+=reach*(1 if key[0]=='+' else -1)
        gaps[key]=float(bd.Edge.make_line(p,end).distance_to(model))-diameter/2
    return dict(diameter_mm=diameter,radial_margin_mm=gaps,
                clear=[key for key,v in gaps.items()if v>1.e-6])


def scan_features(model,z,cfg):
    """Find complete cylindrical strips and square bed edges, abstaining on clipped surfaces."""
    import build123d as bd
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    solid=model.solids()[0]
    groups={}
    bed=set()
    vertical=set()
    for i,f in enumerate(solid.faces()):
        if f.geom_type==bd.GeomType.PLANE:
            nz=f.normal_at().Z
            if nz<-.9999999 and abs(f.bounding_box().max.Z-z)<1e-5:
                bed.update(f.edges())
            elif abs(nz)<1.e-6:
                vertical.update(f.edges())
            continue
        if f.geom_type!=bd.GeomType.CYLINDER:continue
        s=BRepAdaptor_Surface(f.wrapped)
        cylinder=s.Cylinder()
        r=cylinder.Radius()
        u=bd.Vector(cylinder.Axis().Direction().Coord())
        o=bd.Vector(cylinder.Location().Coord())
        if abs(u.Z)>1.-1.e-8:
            vertical.update(f.edges())
        a,b=s.FirstVParameter(),s.LastVParameter()
        # The analytic V parameter of a cylinder is its distance along the axis.
        ends=[o+u*t for t in (a,b)]
        pos=f.position_at(.5,.5)
        bore=(pos-(o+u*((a+b)/2))).dot(f.normal_at())<0
        key=(bore,round(r,6),tuple(sorted(tuple(round(v,6) for v in p)for p in ends)))
        group=groups.setdefault(key,dict(ids=[],ends=ends,angle=0.,area=0.,length=b-a,r=r,u=u))
        group['ids'].append(i)
        group['angle']+=s.LastUParameter()-s.FirstUParameter()
        group['area']+=f.area
    holes=[];pins=[];incomplete=0;other=0
    for (bore,_,_),g in groups.items():
        d=2*g['r'];length=g['length'];u=g['u'];a,b=g['ends']
        if (abs(g['angle']-2*math.pi)>1.e-6 or length<=1.e-6 or not
                math.isclose(g['area'],math.pi*d*length,rel_tol=1.e-6)):
            incomplete+=len(g['ids'])
            continue
        entry=dict(faces=g['ids'],ends_mm=[list(a),list(b)],diameter_mm=d,length_mm=length,
                   axis=list(u),flags=[])
        if bore:
            holes.append(entry)
            flat=abs(u.Z)<1.e-6
            starts=abs(u.Z)>1.-1.e-8 and abs(min(a.Z,b.Z)-z)<1.e-5
            # A full concave cylindrical strip can surround another solid (e.g. an annular recess).
            # Keep the face IDs, but never size it as an empty hole when its midpoint is occupied.
            entry.update(horizontal=flat,bed_entry=starts,center_solid=bool(solid.is_inside((a+b)/2)))
            if entry['center_solid']:
                entry['flags'].append('occupied_axis')
                continue
            if flat:entry['flags'].append('horizontal_roof')
            if starts and 'first_layer_growth_mm' in cfg:
                entry['first_layer_bore_mm']=max(0.,d-2*cfg['first_layer_growth_mm'])
            if entry.get('first_layer_bore_mm',d)<cfg.get('min_bore_mm',0)-1.e-6:
                entry['flags'].append('small_bore')
        else:
            # Exclude tubes and internal journals. A solid axle still needs semantic confirmation.
            solid_center=solid.is_inside((a+b)/2)
            ends=[solid.is_inside(a-u*1.e-4),solid.is_inside(b+u*1.e-4)]
            if not solid_center or ends.count(True)!=1:
                other+=1
                continue
            pins.append(entry)
            entry.update(length_diameter_ratio=length/d,root_end=ends.index(True))
            if length/d>cfg.get('max_pin_ratio',math.inf)+1.e-6:entry['flags'].append('slender')
            if d<cfg.get('min_pin_mm',0)-1.e-6:entry['flags'].append('small_pin')
    square=bed&vertical
    return dict(bores=holes,pins=pins,partial_cylinder_faces=incomplete,other_outer_cylinders=other,
                bed_edge_count=len(bed),square_edge_count=len(square),
                square_edge_mm=math.fsum(e.length for e in square),
                horizontal_bores=sum(h['horizontal']for h in holes),
                flagged_cylinders=sum(bool(f['flags'])for f in holes+pins))
