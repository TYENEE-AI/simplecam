"""Adapter for four-piece axial coupons. Other families reuse gauges.seal and analyze."""
from .common import require,number,sha,save
from .gauges import clean_read,seal,text_id
from pathlib import Path

def pair_kit(layout,profiles,*,hole=None,kit_id='axial-pairs-01'):
    require(layout['units']=='mm' and len(layout['bed_mm'])==2 and
            all(number(x) and x>0 for x in layout['bed_mm']),'print bed dimensions')
    groups={}
    for p in layout['parts']:
        n=p['group'];k=p['type'];pts=p['centers_mm'];ds=p['diameters_mm']
        require(type(n)is int and n>=1 and k in ('A','B','C','D') and
                k not in groups.setdefault(n,{}) and len(p['dots_mm'])==n,'coupon group or fiducial')
        require(p['feature']==('pin'if k in 'BD'else 'hole') and len(pts)==len(ds)
            and (len(ds)>=3 if k=='C'else len(ds)==(1 if k=='D'else 2))
            and all(number(d) and d>0 for d in ds),'coupon features')
        a=int(k!='C')
        require(all(len(v)==2 and all(map(number,v))for v in pts+p['dots_mm'])
            and max(v[a]for v in p['dots_mm'])<pts[0][a]
            and all(l[a]<r[a] and l[1-a]==r[1-a]for l,r in zip(pts,pts[1:])),'feature order from fiducial')
        require(len(p['size_mm'])>=2 and len(p['origin_mm'])>=2 and all(map(number,
            p['size_mm']+p['origin_mm']+[p['thickness_mm'],p['corner_mm'],p['dot_diameter_mm'],p['pin_height_mm']]))
            and all(p['size_mm'][i]>0 and 0<=p['origin_mm'][i]<=layout['bed_mm'][i]-p['size_mm'][i]for i in (0,1)),
            'invalid plate placement')
        groups[n][k]=p
    specimens=[str(i) for i in range(1,len(groups)+1)]
    require(groups and set(groups)==set(range(1,len(groups)+1)) and all(set(g)==set('ABCD')for g in groups.values()),
            'a complete A-D set per group required')
    shape=groups[1]
    for group in groups.values():
        for k,p in group.items():
            require(all(p[x]==shape[k][x]for x in ('size_mm','centers_mm','diameters_mm','pin_height_mm','thickness_mm')),
                    'all replicates must share geometry')
    ladder=shape['C']['diameters_mm']
    hole=len(ladder)-1 if hole is None else hole
    require(type(hole)is int and 1<=hole<=len(ladder) and
            all(x<y for x,y in zip(ladder,ladder[1:])),'select a valid hole on an increasing ladder')
    def pitch(p):return p['centers_mm'][1][1]-p['centers_mm'][0][1]
    require(abs(pitch(shape['A'])-pitch(shape['B']))<1e-6 and
            all(len(set(shape[k]['diameters_mm']))==1 for k in 'AB'),'inconsistent twin pitch or diameter')
    for p in profiles.values():
        require(all(number(p[x])and p[x]>0 for x in ('grams','seconds')) and type(p['support'])is bool and
            all(text_id(p[x])and Path(p[x]).name==p[x]and not any(c in p[x] for c in ('/',chr(92),':'))
                for x in ('project','sliced')),'expected local print files and slice estimates')
    measures=[];tests=[]
    for k in ('A','B','C','D'):
        geo=shape[k];ds=geo['diameters_mm']
        kind='pin'if geo['feature']=='pin'else 'bore'
        for i,d in enumerate(ds):
            if k=='C'and i!=hole-1:continue
            for axis in ('X','Y'):
                measures.append(dict(id=k+str(i+1)+axis,part=k,kind=kind,axis='Z',direction=axis,
                    index=i,nominal_mm=d,review_mm=.60))
        if k in ('A','B'):
            y,z=geo['centers_mm']
            measures.append(dict(id=k+'span',part=k,kind=kind+'_pitch',axis='Y',direction='Y',
                nominal_mm=z[1]-y[1],review_mm=1.,ends=[k+'1Y',k+'2Y']))
    tests.append(dict(id='twins',series='pair',receiver='A',probe='B',index=0,
         clearance_mm=round(shape['A']['diameters_mm'][0]-shape['B']['diameters_mm'][0],4)))
    for i,d in reversed(list(enumerate(shape['C']['diameters_mm']))):
        tests.append(dict(id='fit'+str(i+1),series='ladder',receiver='C',probe='D',index=i,
              clearance_mm=round(d-shape['D']['diameters_mm'][0],4)))
    return seal(dict(id=kit_id,schema='simplecam.gauges/1',units='mm',
        profiles=profiles,specimens=specimens,layout=layout,measures=measures,tests=tests,
        names=dict(A='双孔板',B='双销板',C='五档孔板' if len(ladder)==5 else '阶梯孔板',D='单销')))

def prepare(layout,profiles,out,hole=None,kit_id='axial-pairs-01'):
    kit=pair_kit(clean_read(layout),clean_read(profiles),hole=hole,kit_id=kit_id)
    for p in kit['profiles'].values():
        for name,key in [('project','project_sha256'),('sliced','slice_sha256')]:
            require(sha(out/p[name])==p[key],'different '+name+' file')
    save(out/'kit.json',kit)
    return dict(file=str(out/'kit.json'),kit_sha256=kit['kit_sha256'])
