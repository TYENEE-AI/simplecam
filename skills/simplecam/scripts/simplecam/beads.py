"""Numerical probes of marked deposition. XY beads are capsules at the emitted width."""
from array import array
from collections import defaultdict
import math
import numpy as np
from .common import number,require

EMPTY=np.empty((0,7))
# Each record is x0, y0, x1, y1, width, feature, G-code source line.
LABELS=('Outer wall','Inner wall','Overhang wall','Bridge','Support interface','Support',
        'Support transition','Bottom surface','Top surface','Gap infill','Floating vertical shell',
        'Internal solid infill','Sparse infill')
ROLES={v:i for i,v in enumerate(LABELS)}


class Trace:
    """Separate by object label and Z, including support-only sublayers."""
    def __init__(self):
        self.objects=defaultdict(lambda:defaultdict(lambda:array('d')))
        self.total=0

    def add(self,obj,z,role,line,width,x,y,u,v,arc=None):
        require(obj and number(width) and 0<width<20,'missing object ID or bead width')
        rows=self.objects[obj][round(z,5)]
        kind=ROLES[role]
        if arc:
            i,j,ccw=arc
            r=math.hypot(i,j)
            cx=x+i;cy=y+j
            a=math.atan2(-j,-i)
            sign=1 if ccw else -1
            sweep=sign*((sign*(math.atan2(v-cy,u-cx)-a))%math.tau or math.tau)
            # Chord sagitta <= 0.01 mm, plus endpoint rounding allowed by the parser.
            count=math.ceil(abs(sweep)/max(1e-7,2*math.acos(max(0.,1-.01/r))))
            require(count<=4096,'arc subdivision budget')
            for index in range(1,count):
                angle=a+sweep*index/count
                px=cx+r*math.cos(angle);py=cy+r*math.sin(angle)
                rows.extend((x,y,px,py,width,kind,line))
                x,y=px,py
            self.total+=count-1
        rows.extend((x,y,u,v,width,kind,line))
        self.total+=1
        require(self.total<=2_000_000,'plate deposition budget')

    def split(self):
        while self.objects:
            obj,layers=self.objects.popitem()
            model={};support={}
            for z in sorted(layers):
                q=np.frombuffer(layers.pop(z)).reshape(-1,7)
                active=(q[:,5]>=4)&(q[:,5]<=6)
                if active.any():support[z]=q[active]
                if not active.all():model[z]=q[~active]
            require(model,'label without model')
            yield obj,model,support


def nearest(rows,point):
    """Distance from a query to the closest bead boundary, negative inside."""
    if not len(rows):return math.inf,None
    a=rows[:,:2]
    d=rows[:,2:4]-a
    dot=lambda u,v:np.einsum('ij,ij->i',u,v)
    t=np.clip(dot(point-a,d)/np.maximum(dot(d,d),1.e-16),0,1)
    e=a+t[:,None]*d-point
    delta=np.sqrt(dot(e,e))-rows[:,4]/2
    k=delta.argmin()
    return float(delta[k]),rows[k]


def intervals(segment,rows):
    """Union of capsule intersections with a finite line, measured from the first endpoint."""
    a,b=np.asarray(segment,float)
    length=math.dist(a,b)
    require(length>1e-7,'empty XY section')
    if not len(rows):return []
    unit=(b-a)/length
    normal=np.array([-unit[1],unit[0]])
    raw=[]
    # Clip first by the perpendicular band and then by the finite axial interval.
    start=rows[:,:2]-a
    end=rows[:,2:4]-a
    x,y=start@unit,start@normal
    u,v=end@unit,end@normal
    r=rows[:,4]*.5
    hits=(np.minimum(y,v)<=r)&(np.maximum(y,v)>=-r)&(np.minimum(x,u)<=length+r)&(np.maximum(x,u)>=-r)
    for p,q,t,w,f in zip(x[hits],y[hits],u[hits],v[hits],r[hits]):
        for xi,yi in ((p,q),(t,w)):
            if abs(yi)<=f:
                h=math.sqrt(max(0,f*f-yi*yi));raw.append((xi-h,xi+h))
        dx=t-p;dy=w-q
        l=dx*dx+dy*dy
        if l<1e-18:continue
        lo=0.;hi=length
        for coeff,off,low,high in ((dx,-dx*p-dy*q,0.,l),
                (-dy,dy*p-dx*q,-f*math.sqrt(l),f*math.sqrt(l))):
            if abs(coeff)<1e-12:
                if not low<=off<=high:hi=-1.
            else:
                h1=(low-off)/coeff;h2=(high-off)/coeff
                lo=max(lo,min(h1,h2));hi=min(hi,max(h1,h2))
        if hi>lo:raw.append((lo,hi))
    joined=[]
    for x,y in sorted(raw):
        x=max(0.,float(x));y=min(length,float(y))
        if y<=x:continue
        if not joined or x>joined[-1][1]+1.e-7:joined.append([x,y])
        else:joined[-1][1]=max(joined[-1][1],y)
    return joined


def unsupported(segment,previous,support):
    """Largest unsupported run and adjacent backed lengths, along one actual bead chord."""
    length=math.dist(*segment)
    spans=[[0.,0.],*intervals(segment,previous),[length,length]]
    gaps=[(c-b,b-a,d-c,b,c)for (a,b),(c,d)in zip(spans,spans[1:]) if c-b>1.e-7]
    if not gaps:return dict(span_mm=0.,anchor_mm=[0.,0.],support_overlap=False)
    gap,left,right,start,end=max(gaps)
    overlap=any(max(start,a)<min(end,b)for a,b in intervals(segment,support))
    return dict(span_mm=gap,anchor_mm=[left,right],support_overlap=overlap,
                gap_range_mm=[start,end])


def _centres(rows):
    """Interior discs cover a subset of each capsule. Misses remain inconclusive."""
    from scipy.spatial import cKDTree
    start=rows[:,:2];delta=rows[:,2:4]-start
    steps=np.maximum(1,np.ceil(np.linalg.norm(delta,axis=1)/np.maximum(.12,rows[:,4])))
    require(steps.sum()+len(rows)<=120000,'layer sample budget')
    counts=steps.astype(int)+1
    ids=np.repeat(np.arange(len(rows)),counts)
    u=(np.arange(len(ids))-np.repeat(counts.cumsum()-counts,counts))/steps[ids]
    points=start[ids]+delta[ids]*u[:,None]
    return ids,rows[ids,4]/2,cKDTree(points)


def _anchored(samples,lower,n):
    """A pair of overlapping discs is positive evidence. Neither area nor bond strength is inferred."""
    hit=np.zeros(n,bool)
    if lower is not None:
        ix,r,tree=samples
        _,s,other=lower
        d,j=other.query(tree.data)
        hit[ix[d+1e-7<r+s[j]]]=True
    return hit


def _groups(samples,n):
    """Undirected same-layer connected components in the sampled under-approximation."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    ids,r,tree=samples
    radius=float(2*r.max())
    require(tree.count_neighbors(tree,radius)<1_200_000,'layer neighbour budget')
    i,j=tree.query_pairs(radius,output_type='ndarray').T
    keep=(ids[i]!=ids[j]) & (np.linalg.norm(tree.data[i]-tree.data[j],axis=1)+1e-7<r[i]+r[j])
    a,b=ids[i[keep]],ids[j[keep]]
    graph=coo_matrix((np.ones(len(a),bool),(a,b)),shape=(n,n))
    return connected_components(graph,directed=False)


def connectivity(model,support,h,gap):
    """Screen incoming paths, keeping bridge, interface and missing-layer evidence separate."""
    out=dict(scope='sampled_xy_bead_contact',status='pass',layers=len(model),checked=0,
             first_islands=None,missing_predecessors=0,unsupported_candidates=0,bridge_review=0,
             support_backed=0,unknown_support=0,events=[],omitted_events=0)
    prior=None;last=None
    for z,rows in sorted(model.items()):
        try:
            current=_centres(rows)
            on_bed=abs(z-h)<1e-5
            continuous=last is not None and abs(z-last-h)<1e-5
            if not on_bed and not continuous:out['missing_predecessors']+=1
            anchored=_anchored(current,prior if continuous else None,len(rows))
            # Skip graph construction if every continuous extrusion run has direct backing.
            delta=rows[:-1,2:4]-rows[1:,:2]
            starts=np.r_[0,np.flatnonzero(np.linalg.norm(delta,axis=1)>1e-7)+1]
            if on_bed or not np.logical_or.reduceat(anchored,starts).all():
                count,labels=_groups(current,len(rows))
                if on_bed:out['first_islands']=int(count)
                else:
                    backed=np.bincount(labels[anchored],minlength=count)>0
                    below=None if gap is None else support.get(round(z-h-gap,5))
                    contact=_anchored(current,_centres(below) if below is not None else None,len(rows))
                    for label in np.flatnonzero(~backed):
                        selected=labels==label
                        if contact[selected].any():
                            out['support_backed']+=1
                            continue
                        group=rows[selected]
                        kind=('bridge_review' if (group[:,5]==ROLES['Bridge']).any() else
                              'unknown_support' if support and gap is None else 'unsupported_candidates')
                        out[kind]+=1;out['status']='unknown'
                        if len(out['events'])<16:
                            out['events'].append(dict(z_mm=z,reason=kind,bed_xy_mm=group[0,:2].tolist(),
                                first_line=int(group[0,6]),last_line=int(group[-1,6]),segments=len(group)))
                        else:out['omitted_events']+=1
            out['checked']+=1
            prior,last=current,z
        except (ValueError,ImportError,RuntimeError) as exc:
            return dict(out,status='unknown',reason=str(exc)[:120],stopped_mm=z)
    if not model or out['first_islands'] is None or out['missing_predecessors']:out['status']='unknown'
    return out


def ray_margins(triangles,point):
    """Distance from six semi-infinite rays to mesh surfaces.
    Minima occur at ray origin, face hit or projected boundary edge.
    """
    a,b,c=np.asarray(triangles,float).transpose(1,0,2)-point
    dot=lambda u,v:np.einsum('ij,ij->i',u,v)
    n=np.cross(b-a,c-a)
    nn=dot(n,n)
    require(len(nn) and np.isfinite(nn).all(),'empty or invalid tool mesh')
    # Distance to triangle planes when the perpendicular foot is inside.
    inside=(nn>1.e-16)
    edges=[(a,b),(b,c),(c,a)]
    for x,y in edges:
        inside &= dot(n,np.cross(x,y))>=-1.e-13
    best=float(np.min(np.where(inside,dot(n,a)**2/np.maximum(nn,1.e-20),np.inf)))
    x=np.concatenate([e[0]for e in edges])
    d=np.concatenate([e[1]for e in edges])-x
    def nearest_edges(x,d):
        t=np.clip(-dot(x,d)/np.maximum(dot(d,d),1.e-20),0.,1.)
        f=x+t[:,None]*d
        return dot(f,f),t
    best=min(best,float(nearest_edges(x,d)[0].min()))
    out={}
    for k,letter in enumerate('XYZ'):
        i,j=(k+1)%3,(k+2)%3
        # Interior piercing (include shared triangle edges).
        weights=np.array([p[:,i]*q[:,j]-p[:,j]*q[:,i] for p,q in edges])
        hit=((weights>=-1e-12).all(0)|(weights<=1.e-12).all(0))&(abs(n[:,k])>1.e-12)
        z=dot(n,a)[hit]/n[hit,k]
        u=x[:,[i,j]];v=d[:,[i,j]]
        dist2,t=nearest_edges(u,v)
        at=x[:,k]+t*d[:,k]
        for sign,label in ((1,'+'),(-1,'-')):
            r=0. if np.any(z*sign>=-1.e-9) else min(best,float(np.min(np.where(at*sign>=0,dist2,np.inf))))
            out[label+letter]=math.sqrt(max(r,0.))
    return out
