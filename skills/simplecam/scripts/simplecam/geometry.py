"""Continuous translation screen. Box overlap is only a candidate for general shapes."""
import math
from itertools import combinations
from pathlib import Path

from .common import number, require, sha

ZERO = (0, 0, 0)


def vec(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(map(number, v))


def sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def overlap(a, b, start, end):
    """Open interiors, relative offsets, t in [0,1]. Contact alone is not penetration."""
    lo, hi = 0., 1.
    for i, v in enumerate(sub(end, start)):
        near = b[0][i] - a[1][i] - start[i]
        far = b[1][i] - a[0][i] - start[i]
        if v:
            lo = max(lo, min(near/v, far/v))
            hi = min(hi, max(near/v, far/v))
        elif not near < 0 < far:
            return None
        if hi <= lo:
            return None
    return lo, hi


def step_shape(row, root):
    import build123d as bd
    from OCP.gp import gp_Trsf
    f = (Path(root) / row['file']).resolve()
    require(f.suffix.lower() in ('.step', '.stp') and sha(f)==row['sha256'], 'STEP identity')
    matrix = row['matrix_mm']
    require(len(matrix)==4 and all(len(r)==4 for r in matrix)
            and matrix[3]==[0,0,0,1], 'matrix_mm')
    axes = [r[:3] for r in matrix[:3]]
    require(all(abs(math.hypot(*u)-1)<1e-8 for u in axes)
            and all(abs(sum(x*y for x,y in zip(u,v)))<1e-8 for u,v in combinations(axes,2)),
            'rigid transform')
    transform = gp_Trsf()
    transform.SetValues(*(n for r in matrix[:3] for n in r))
    require(not transform.IsNegative(), 'reflected transform')
    # STEP placements rounded in JSON can leave an incidental scale of 1+1e-10.
    # Only discard that drift after strict rigid/handedness checks above.
    transform.SetScaleFactor(1.0)
    shape = bd.import_step(f).moved(bd.Location(transform))
    require(shape.volume>0 and shape.is_valid, 'solid STEP')
    return shape


def volume(a,b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    common=BRepAlgoAPI_Common(a.wrapped,b.wrapped)
    require(common.IsDone(), 'STEP Boolean')
    props=GProp_GProps()
    BRepGProp.VolumeProperties_s(common.Shape(),props)
    return abs(props.Mass())


def axial(a,b,start,end):
    """Exact translational set for planar boundaries and axial cylinders.

    Every newly occupied point is crossed by a leading face. Test its prism
    separately to preserve bores and avoid a large, fragile fused Boolean.
    """
    import build123d as bd
    v=sub(end,start)
    length=math.hypot(*v)
    if length<1e-7:
        return None
    unit=bd.Vector(v).normalized()
    leading=[]
    for f in a.faces():
        if f.geom_type==bd.GeomType.PLANE:
            cosine=f.normal_at().dot(unit)
            if cosine>1e-12:
                leading.append(f)
        elif f.geom_type!=bd.GeomType.CYLINDER or f.axis_of_rotation.direction.cross(unit).length>1e-12:
            return None
    if not leading:
        return None
    bb=b.bounding_box()
    def candidate(shape):
        box=shape.bounding_box()
        return all(u<=v and w>=x for u,v,w,x in zip(box.min,bb.max,box.max,bb.min))
    shift=bd.Location(start)
    first=a.moved(shift)
    if candidate(first):
        initial=volume(first,b)
        if initial>1e-8:
            return 'blocked',dict(t=0.,common_mm3=initial)
    for face in leading:
        prism=bd.Solid.extrude(face,v).moved(shift)
        if not candidate(prism):
            continue
        if not prism.is_valid or prism.volume<=0:
            return None
        hit=volume(prism,b)
        if hit>1e-8:
            return 'blocked',dict(swept_common_mm3=hit,method='face_prism')
    return 'pass',None


def refine(a, b, start, end, window):
    """Block on a positive common volume. Certify clear subintervals by a distance bound."""
    import build123d as bd
    speed = math.dist(start, end)
    if speed==0:
        hit=volume(a.moved(bd.Location(start)),b)
        return ('blocked',dict(t=0.,common_mm3=hit)) if hit>1e-8 else ('pass',None)
    stack, uncertain = [window], False
    # Unresolved tangencies and narrow passages stay unknown at the evaluation budget.
    for _ in range(256):
        if not stack:
            return 'unknown' if uncertain else 'pass', None
        lo, hi = stack.pop()
        t = (lo+hi)/2
        delta = tuple(x+(y-x)*t for x,y in zip(start, end))
        shifted = a.moved(bd.Location(delta))
        # OCC boundary distance may be positive for a solid fully inside another.
        # Check for interior overlap before using it as a clearance bound.
        hit=volume(shifted,b)
        if hit > 1e-8:
            return 'blocked', {'t':t, 'common_mm3':hit}
        if _==0:
            for args in ((a,b,start,end),(b,a,sub(ZERO,start),sub(ZERO,end))):
                try:
                    certificate=axial(*args)
                except Exception:
                    certificate=None  # Unsupported prism, retain distance-based fallback.
                if certificate:
                    return certificate
        gap = max(0., shifted.distance_to(b) - 1e-6)
        if gap > speed*(hi-lo)/2:
            continue
        if speed*(hi-lo) <= 1e-5:
            uncertain = True
        else:
            # Distance is Lipschitz under translation. Remove the proven central
            # interval, so a long, narrow channel does not require a fixed grid.
            radius = gap/speed
            stack.extend([(lo,t-radius),(t+radius,hi)])
    return 'unknown', {'reason':'interval_budget','remaining':len(stack)}


def sweep(parts, paths, prior, root, cache=None, *, inserting=False, subassembly=False):
    """Synchronized waypoints; test the installed set and moving pairs in relative coordinates."""
    shapes, boxes = cache or ({}, {})
    results = []
    for i in [*paths,*prior]:
        if i in boxes:
            continue
        p = parts[i]
        if p.get('file'):
            shapes[i] = step_shape(p, root)
            bb = shapes[i].bounding_box()
            boxes[i] = [list(bb.min),list(bb.max)]
        else:
            box = p.get('aabb_mm')
            require(box and len(box)==2 and all(map(vec,box))
                    and all(u<v for u,v in zip(*box)), f'{i} aabb_mm')
            boxes[i] = box
    if inserting and prior:
        # A finite path entirely inside an enclosure is insufficient evidence of access.
        outer = [[fn(boxes[j][side][k] for j in prior) for k in range(3)]
                 for side,fn in enumerate((min,max))]
        for i,w in paths.items():
            if overlap(boxes[i],outer,w[0],w[0]):
                results.append(dict(parts=[i],status='unknown',segment=0,window=None,witness=None))
    pairs = [(i,j) for i in paths for j in prior]
    pairs.extend((i,j) for i,j in combinations(paths,2) if not subassembly or paths[i]!=paths[j])
    for i,j in pairs:
        u, v = paths[i], paths.get(j,[ZERO]*len(paths[i]))
        require(len(u)==len(v), 'synchronize moving pairs')
        relative = [sub(x,y) for x,y in zip(u,v)]
        for seg,(x,y) in enumerate(zip(relative,relative[1:]),1):
            window = overlap(boxes[i],boxes[j],x,y)
            if window is None:
                continue
            if i in shapes and j in shapes:
                state, witness = refine(shapes[i],shapes[j],x,y,window)
            elif not any(p in shapes for p in (i,j)) and all(parts[p].get('geometry')=='box' for p in (i,j)):
                state, witness = 'blocked', {'t':sum(window)/2}
            else:
                state, witness = 'unknown', None
            if state!='pass':
                results.append(dict(parts=[i,j],status=state,segment=seg,window=window,witness=witness))
                if state=='blocked':
                    break
    return results
