"""Bounded read-only cross-check of single-volume Bambu project bodies against a source plate."""
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from io import BytesIO
import numpy as np
from .common import require


def xml(buf):
    require(b'<!' not in buf.replace(b'\0',b''),'unsupported XML declarations')
    return ET.fromstring(buf)


def transform(node):
    a=np.array(node.get('transform','1 0 0 0 1 0 0 0 1 0 0 0').split(),float).reshape(4,3)
    require(np.isfinite(a).all()and abs(np.linalg.det(a[:3])-1)<1e-5 and
            np.allclose(a[:3].T@a[:3],np.eye(3),atol=1e-5,rtol=0),'non-rigid placement')
    return np.column_stack((a,[0,0,0,1]))


def solids(main,z=None):
    require(main.get('unit','millimeter')=='millimeter','unsupported length unit')
    outer=main.findall('./{*}resources/{*}object')
    table={i.get('id'):i for i in outer}
    require(len(outer)==len(table)>0,'ambiguous objects')
    components={}
    count=0
    for b in main.findall('./{*}build/{*}item'):
        require(b.get('printable','1')in ('1','true'),'nonprinting body')
        obj=table[b.attrib['objectid']];mat=transform(b)
        refs=obj.findall('./{*}components/{*}component')
        if refs:
            require(z is not None and len(refs)==1,'expected one volume per instance')
            ref=refs[0]
            path=ref.attrib['{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path'].lstrip('/')
            require(path.startswith('3D/Objects/') and '..'not in path,'unexpected component reference')
            if path not in components:
                volume=xml(z.read(path))
                require(volume.get('unit','millimeter')=='millimeter','component length unit')
                components[path]=volume
            matches=[o for o in components[path].findall('./{*}resources/{*}object')if o.get('id')==ref.attrib['objectid']]
            require(len(matches)==1,'unresolved component')
            obj=matches[0];mat=transform(ref)@mat
        pt=np.asarray([[v.get(k)for k in 'xyz'] for v in obj.findall('./{*}mesh/{*}vertices/{*}vertex')],float)
        fc=np.asarray([[v.get(k)for k in ('v1','v2','v3')]for v in obj.findall('./{*}mesh/{*}triangles/{*}triangle')],int)
        count+=len(fc)
        require(3<len(pt) and 3<len(fc) and count<=3000000 and np.isfinite(pt).all()
                and fc.min()>=0 and fc.max()<len(pt),'invalid or oversized component')
        yield (pt@mat[:3,:3]+mat[3,:3])[fc]


def check(original,output,limit=256*1024**2):
    with ZipFile(BytesIO(output))as z:
        members=z.infolist()
        require(len(members)==len(set(i.filename.lower()for i in members))<=4096 and
                sum(t.file_size for t in members)<=limit,'ambiguous or oversized component archive')
        source=solids(xml(original))
        target=solids(xml(z.read('3D/3dmodel.model')),z)
        rows=[]
        for a,b in zip(source,target,strict=True):
            require(a.shape==b.shape,'different triangle count')
            d=float(np.max(np.abs(a-b)))
            rows.append(dict(triangles=len(a),max_vertex_error_mm=d))
        require(rows,'empty model')
        return dict(instances=len(rows),triangles=sum(t['triangles'] for t in rows),
                    max_vertex_error_mm=max(t['max_vertex_error_mm'] for t in rows))

def suggest_shifts(src,footprints,names,build,inset):
    """Keep XY order and unit rotations. Use the observed brim/support footprint as a trial estimate."""
    target={p['name']:p['bbox']for p in footprints}
    require(len(target)==len(footprints)==len(src)==len(set(names.values())),'ambiguous object footprints')
    shifts={x['code']:[0.,0.] for x in src}
    for axis in (0,1):
        moving=sorted(src,key=lambda x:x['bounds_mm'][0][axis])
        for i,q in enumerate(moving):
            a,b=q['bounds_mm']
            key=q['code']
            r=target[names[key]]
            low=inset-min(a[axis],r[axis])
            high=build[axis]-inset-max(b[axis],r[axis+2])
            delta=round(max(low+.5,min(high-.5,0.)),6)
            for p in moving[:i]:
                gap=a[axis]-p['bounds_mm'][1][axis]
                j=1-axis
                if gap>0 and a[j]<p['bounds_mm'][1][j] and b[j]>p['bounds_mm'][0][j]:
                    delta=max(delta,min(6.,gap)-gap+shifts[p['code']][axis])
            require(low<=delta<=high,'no simple ordered shift fits reserved area')
            shifts[key][axis]=round(delta,6)
    return shifts
