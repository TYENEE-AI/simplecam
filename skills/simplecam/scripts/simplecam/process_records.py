"""File-bound, immutable process observations. A failed specimen must still be reported."""
import json,math,os,tempfile
from pathlib import Path
from .common import digest,key_by_id,number,require,save,sha
from .gauges import clean_read,text_id,fingerprint
from .process_orders import seal,templates

def verify(order,receipt,root=None):
    require(order==seal(order['request']) and receipt['schema']=='simplecam.process-receipt/1'
            and receipt['order_sha256']==order['order_sha256'] and text_id(receipt['owner'])
            and receipt['scope_sha256']==digest(order['request']['scope']),'order or owner mismatch')
    require(all(receipt.get(k)is True for k in ('geometry_verified','recipe_verified','paths_verified')),
            'CAD owner and slicer confirmation required')
    def check(ref,ext):
        require(fingerprint(ref['sha256']) and Path(ref['file']).suffix.lower() in ext,'invalid file reference')
        if root is not None:
            p=root/ref['file']
            require(p.stat().st_size and sha(p)==ref['sha256'],'changed owner artifact')
    check(receipt['slice'],('.gcode','.3mf','.gco'))
    index=key_by_id(receipt['samples'])
    require(set(index)=={k for t in order['tests']for k in t['samples']},'specimen list changed')
    identifiers=set();occupied=[];geometry={}
    theta=math.radians(order['request']['axis_deg'])
    for t in order['tests']:
        a,b,_=t['geometry']['bounds_mm']
        dx,dy=abs(math.cos(theta)),abs(math.sin(theta))
        w,h=dx*a+dy*b,dy*a+dx*b
        for sid in t['samples']:
            row=index[sid];name=row['object_id']
            require(text_id(name) and name.strip() not in identifiers and row['geometry_sha256']==t['geometry_sha256'],
                    'missing or duplicate object, changed coupon')
            identifiers.add(name.strip())
            check(row['step'],('.step','.stp'))
            require(geometry.setdefault(row['step']['sha256'],row['geometry_sha256'])==row['geometry_sha256'],
                    'same STEP reused for different coupon geometry')
            x,y=row['plate_xy_mm']
            require(all(number(i) and i>=0 for i in (x,y)) and
                    all(x+w<=x0+1e-6 or x>=x1-1e-6 or y+h<=y0+1e-6 or y>=y1-1e-6 for x0,x1,y0,y1 in occupied),
                    'use distinct nonoverlapping AABB positions')
            occupied.append((x,x+w,y,y+h))

def bind(order_file,receipt_file,observations):
    order=clean_read(order_file);receipt=clean_read(receipt_file)
    verify(order,receipt,receipt_file.parent)
    _,form=templates(order)
    form['receipt_sha256']=digest(receipt)
    with observations.open('x',encoding='utf8')as fp:json.dump(form,fp,indent=2,ensure_ascii=False)
    return dict(file=str(observations),receipt_sha256=form['receipt_sha256'],physical_release=False)

def measure(f,x,r,u):
    if f=='foot':
        # Net radial intrusion after slicer compensation. Each diameter contributes u/2.
        return max(0.,max((r['middle_'+a+'_mm']-r['first_'+a+'_mm'])/2+u for a in 'xy'))
    if f=='horizontal_bore':return max(abs(v-x)+u for v in r.values())
    if f=='wall':return max(0.,r['thinnest_mm']-u)
    if f=='snap_cycle':return r['set_mm']+u
    return r['sag_mm'if f=='bridge'else 'deviation_mm']+u

def evaluate(order,receipt,form):
    verify(order,receipt)
    require(form['schema']=='simplecam.process-observations/1' and
        form['order_sha256']==order['order_sha256'] and form['receipt_sha256']==digest(receipt)
        and form['origin']in ('observed','simulation') and text_id(form['run_id']) and text_id(form['instrument']),
        'record identity')
    require(all(form.get(k)is True for k in ('same_process','as_printed','cooled','zeroed')),'process confirmation')
    u,res=form['uncertainty_mm'],form['resolution_mm']
    require(all(number(v) and v>0 for v in (u,res)) and u>=res/2,'measurement accuracy')
    samples=key_by_id(form['samples'])
    require(samples.keys()==key_by_id(receipt['samples']).keys(),'missing printed specimen')
    req=order['request'];cfg=order['family_definition'];family=req['family'];criteria=req['acceptance']
    out=[]
    for t in order['tests']:
        x=t['level'];values=[];failures=[]
        for name in t['samples']:
            obs=samples[name];r=obs['readings']
            require(type(obs['defect'])is bool and set(r)==set(cfg['readings']),'incomplete readings or defect flag')
            if obs['defect']:
                require(text_id(obs['reason']),'record the defect')
                failures.append(name)
            for k,v in r.items():
                if k=='completed_cycles':
                    require(type(v)is int and v>=0,'completed cycles')
                    if v<x and name not in failures:failures.append(name)
                elif not (v is None and obs['defect']):
                    require(number(v) and v>=0 and abs(v/res-round(v/res))<1e-5,'invalid instrument grid or value')
                    if family in ('horizontal_bore','foot','wall'):require(v>0,'positive measurement')
            if None not in r.values():
                values.append(measure(family,x,r,u))
        bound=round((min if family=='wall'else max)(values),9)if values else None
        valid=not failures and (bound>=criteria[cfg['limit']] if family=='wall'else bound<=criteria[cfg['limit']])
        signature=dict(family=family,parameters=order['parameters'],scope=req['scope'],axis_deg=req['axis_deg'],level=x)
        out.append(dict(**signature,key=digest(signature),bound_mm=bound,acceptance=criteria,failures=failures,
                        specimens=len(t['samples']),measured=len(values),accepted=valid))
    return dict(schema='simplecam.process-result/1',origin=form['origin'],run_id=form['run_id'].strip(),
        device_id=req['scope']['device_id'],observations_sha256=digest(form),levels=out,physical_release=False)

def publish(order_file,receipt_file,form_file,library):
    order=clean_read(order_file);receipt=clean_read(receipt_file);form=clean_read(form_file)
    verify(order,receipt,receipt_file.parent)
    result=evaluate(order,receipt,form)
    require(result['origin']=='observed','no simulation in observed library')
    record=dict(order=order,receipt=receipt,form=form,result=result)
    directory=Path(library)/'process-observed';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(digest([result['device_id'],result['run_id']])+'.json')
    with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=directory,delete=False) as fp:
        json.dump(record,fp,ensure_ascii=False,indent=2,allow_nan=False)
    try:
        try:
            if os.name=='nt':os.rename(fp.name,path)
            else:os.link(fp.name,path)
        except FileExistsError:require(clean_read(path)==record,'conflicting print run')
    finally:Path(fp.name).unlink(missing_ok=True)
    return dict(file=str(path),sha256=sha(path),result=result,physical_release=False)

def inventory(library):
    groups={}
    for path in sorted((Path(library)/'process-observed').glob('*.json')):
        record=clean_read(path)
        r=evaluate(record['order'],record['receipt'],record['form'])
        require(r==record['result'] and r['origin']=='observed' and path.stem==digest([r['device_id'],r['run_id']]),
                'measurement record changed')
        for v in r['levels']:
            g=groups.setdefault(v['key'],{k:v[k]for k in ('key','family','scope','parameters','axis_deg','level')})
            g.setdefault('records',[]).append(dict(run_id=r['run_id'],file=path.name,sha256=sha(path),
                **{k:v[k]for k in ('specimens','measured','bound_mm','failures','acceptance','accepted')}))
            g['specimens']=g.get('specimens',0)+v['specimens']
            g['defects']=g.get('defects',0)+len(v['failures'])
            if v['bound_mm'] is not None:
                g['bound_mm']=(min if v['family']=='wall'else max)(g.get('bound_mm',v['bound_mm']),v['bound_mm'])
    return dict(schema='simplecam.process-library/1',groups=list(groups.values()),
                inventory_sha256=digest(groups),physical_release=False)
