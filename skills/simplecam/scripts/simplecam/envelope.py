"""Source-bound motion geometry. No mutation of a library definition."""
from .common import require, number, sha
from .geometry import step_shape, vec
from pathlib import Path
import numpy as np
import manifold3d as md


def rigid(value):
    m=np.asarray(value,dtype=float)
    require(m.shape==(4,4) and np.isfinite(m).all() and np.array_equal(m[3],[0,0,0,1])
            and np.max(abs(m[:3,:3].T@m[:3,:3]-np.eye(3)))<1e-8
            and np.linalg.det(m[:3,:3])>0, 'rigid pose')
    return m


def solid(s):
    require(s.status()==md.Error.NoError and s.volume()>0 and not s.is_empty(),'invalid motion mesh')
    return s


def bounds(s):
    return np.asarray(s.bounding_box()).reshape(2,3)


def build(p,root,cache):
    """Box coords in world, or STEP definition and world-from-local pose."""
    if not p.get("file"):
        box=p.get('aabb_mm')
        require(p.get('geometry')=='box' and len(box)==2 and all(map(vec,box)) and
                all(u<v for u,v in zip(*box)),'no solid geometry')
        size=np.array(box[1])-box[0]
        return solid(md.Manifold.cube(size).translate(box[0])),dict(source="solid_box")
    h=p['sha256']
    require(sha(Path(root)/p['file'])==h,"STEP identity")
    m=rigid(p["matrix_mm"])
    if h not in cache:
        shape=step_shape(dict(p,matrix_mm=np.eye(4).tolist()),root)
        # Re-mesh independently when seam welding at a given precision fails.
        for tol,angle in ((.001,.08),(.0005,.05),(.002,.10)):
            verts,faces=shape.tessellate(tol,angle)
            v=np.array([tuple(i) for i in verts])
            for precision in (8,7,6):
                pts,idx=np.unique(np.round(v,precision),axis=0,return_inverse=True)
                tri=np.ascontiguousarray(idx.ravel()[np.asarray(faces)],dtype=np.uint64)
                valid=(tri[:,0]!=tri[:,1])&(tri[:,1]!=tri[:,2])&(tri[:,2]!=tri[:,0])
                model=md.Manifold(md.Mesh64(pts,tri[valid]))
                if model.status()!=md.Error.NoError:continue
                err=abs(model.volume()-shape.volume)/shape.volume
                if err>.003:continue
                cache[h]=(solid(model),dict(source='STEP',sha256=h,relative_volume_error=err,
                    triangles=model.num_tri(),tessellation=[tol,angle],weld_decimals=precision))
                break
            if h in cache:break
        require(h in cache,'STEP tessellation not closed or inconsistent volume')
    model,row=cache[h]
    return solid(model.transform(m[:3])),row


def separate(whole,port):
    """Half-space extraction only if the whole protrusion fits the specified port."""
    o=np.array(port["origin_mm"],float)
    a=np.asarray(port["axis"],float)
    depth=port.get("projection_mm")
    d=port.get("diameter_mm")
    collar=port.get("collar_diameter_mm") or d
    require(number(depth) and depth>0 and number(d) and d>0 and number(collar) and collar>=d
            and abs(np.linalg.norm(a)-1)<1e-8, "incomplete protrusion")
    a=a/np.linalg.norm(a)
    collar_length=port.get('collar_projection_mm') or 0
    require(number(collar_length) and 0<=collar_length<depth,'collar extent')
    cut=float(o@a-depth+1.e-6)
    shaft,housing=whole.split_by_plane(a,cut)
    solid(shaft);solid(housing)
    components=shaft.decompose()
    if len(components)>1:
        # A separate annular shoulder can belong to the housing. Never rotate
        # a second solid simply because it projects past the same datum.
        tips=[];rings=[]
        for sub in components:
            v=sub.to_mesh64().vert_properties[:,:3]-o
            z=v@a
            if abs(z.max())<.005:
                tips.append(sub)
            else:
                require(collar_length>0 and z.max()<=-depth+collar_length+.005
                        and np.max(np.linalg.norm(v-np.outer(z,a),axis=1))<=collar/2+.005,
                        'extra component across shaft base')
                rings.append(sub)
        require(len(tips)==1,'ambiguous shaft')
        shaft=tips[0]
        if rings:
            housing=solid(md.Manifold.compose([housing,*rings]))
    diff=abs(housing.volume()+shaft.volume()-whole.volume())
    require(diff<max(1.e-6,whole.volume()*1.e-9),'split volume')
    u=shaft.to_mesh64().vert_properties[:,:3]-o
    z=u@a
    radius=np.linalg.norm(u-np.outer(z,a),axis=1)
    outer=radius[z>-depth+collar_length+1.e-4]
    require(abs(z.max())<.005 and radius.max()<=collar/2+.005 and outer.size
            and abs(outer.max()-d/2)<.012, 'geometry not isolated to the output axis')
    return shaft,housing,dict(cut_mm=cut,volume_error_mm3=diff,diameter_mm=float(2*outer.max()),
       shaft_mm3=shaft.volume(),housing_mm3=housing.volume(),mode='exposed_rotor')
