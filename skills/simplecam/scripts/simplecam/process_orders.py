"""Parameterized calibration orders for CAD owners. No external programs or print dispatch."""
from pathlib import Path
import math
from .common import digest,number,require,save
from .gauges import clean_read,text_id,fingerprint

FAMILIES=clean_read(Path(__file__).resolve().parents[2]/'assets/process_tests.json')
SCOPE_TEXT=('model','device_id','material','lot','conditioning','environment','plate')
SCOPE_NUM=('nozzle_mm','layer_mm','speed_mm_s','nozzle_c','bed_c','flow_ratio')

def scope_valid(s):
    require(s['process']=='fdm' and s['support'] is False and fingerprint(s['preset_sha256']),'unsupported or unbound process')
    require(all(text_id(s[k]) and s[k]==s[k].strip() for k in SCOPE_TEXT),'missing process or lot')
    require(all(number(s[k]) and s[k]>0 for k in SCOPE_NUM) and s['layer_mm']<s['nozzle_mm']
            and number(s['fan_pct']) and 0<=s['fan_pct']<=100,'invalid process condition')
    digest(s)

def design(f,x,p):
    """Local XYZ; profile extrusion along +Y; lower corner at bed origin."""
    require(number(x) and x>0,'positive test level')
    require(set(p)==set(FAMILIES[f]['parameters']) and all(number(v) and v>0 for v in p.values()),'parameter set')
    ops=[]
    def box(dx,dy,dz,a=0,b=0,c=0):
        ops.append(dict(add_box_mm=[dx,dy,dz],origin_mm=[a,b,c]))
    if f=='bridge':
        a,b=p['anchor_a_mm'],p['anchor_b_mm']
        d,w,h=a+b+x,p['width_mm'],p['rise_mm']
        box(a,w,h);box(b,w,h,a+x)
        box(d,w,p['deck_mm'],c=h)
        size=[d,w,h+p['deck_mm']]
    elif f=='overhang':
        require(x<90,'overhang uses angle from horizontal between 0 and 90')
        a,r,t,w=p['heel_mm'],p['run_mm'],p['web_mm'],p['width_mm']
        top=a+r*math.tan(math.radians(x))
        ops.append(dict(add_profile_xz_mm=[[0,0],[a,0],[a,a],[a+r,top],[a+r,top+t],[a,a+t],[0,a+t]],depth_y_mm=w))
        size=[a+r,w,top+t]
    elif f=='foot':
        s,h=p['size_mm'],p['height_mm']
        require(s>x,'bore outside plate')
        box(s,s,h)
        ops.append(dict(cut_through='Z',diameter_mm=x,entry_mm=[s/2,s/2,0]))
        size=[s,s,h]
    elif f=='horizontal_bore':
        s,h=x+2*p['edge_mm'],p['depth_mm']
        box(h,s,s)
        ops.append(dict(cut_through='X',diameter_mm=x,entry_mm=[0,s/2,s/2]))
        size=[h,s,s]
    elif f=='wall':
        l,z,a,w=p['length_mm'],p['height_mm'],p['base_mm'],p['footprint_mm']
        require(w>x,'wall outside base')
        box(l,w,a);box(l,x,z,b=(w-x)/2,c=a)
        size=[l,w,a+z]
    elif f=='snap_cycle':
        require(type(x)is int and p['deflection_mm']<p['beam_mm'],'cycle target or deflection')
        g,l,t,w=p['grip_mm'],p['beam_mm'],p['thickness_mm'],p['width_mm']
        box(g,3*t,w);box(l,t,w,g,t)
        size=[g+l,3*t,w]
    else:raise ValueError('unregistered coupon')
    require(all(number(v) and v>0 for v in size),'invalid coupon')
    return dict(operations=ops,bounds_mm=size)

def seal(request):
    f=request['family']
    cfg=FAMILIES[f]
    require(set(request)<={'family','levels','scope','axis_deg','parameters','acceptance','repeat'},'unknown coupon input')
    s=request['scope'];scope_valid(s)
    axis=request['axis_deg'];n=request.get('repeat',3)
    require(number(axis) and 0<=axis<360 and type(n)is int and 3<=n<=30,'azimuth or repeat count')
    limits=request['acceptance']
    require(set(limits)=={cfg['limit']}and number(limits[cfg['limit']])and limits[cfg['limit']]>=0,'acceptance required')
    if f=='wall':require(limits['min_actual_mm']>0,'positive wall requirement')
    par={**cfg['parameters'],**request.get('parameters',{})}
    levels=request['levels']
    require(isinstance(levels,list) and 1<=len(levels)<=50 and len(set(levels))==len(levels),'distinct test levels')
    tests=[]
    for i,x in enumerate(levels):
        geo=design(f,x,par)
        tests.append(dict(id='T'+str(i+1),level=x,geometry=geo,geometry_sha256=digest(geo),
                          samples=[f'T{i+1}-{j+1}'for j in range(n)]))
    order=dict(schema='simplecam.process-order/1',request=request,parameters=par,tests=tests,
        family_definition=cfg,units='mm',orientation='rotate about +Z by axis_deg from local +X',
        authority='cad_owner_then_slicer',physical_release=False)
    return dict(order,order_sha256=digest(order))

def templates(order):
    token=order['order_sha256']
    receipt=dict(schema='simplecam.process-receipt/1',order_sha256=token,owner='',slice=dict(file='',sha256=''),
        scope_sha256=digest(order['request']['scope']),geometry_verified=False,recipe_verified=False,
        paths_verified=False,samples=[])
    form=dict(schema='simplecam.process-observations/1',order_sha256=token,receipt_sha256='',
        origin='observed',run_id='',instrument='',resolution_mm=None,uncertainty_mm=None,
        same_process=False,as_printed=False,cooled=False,zeroed=False,samples=[])
    for test in order['tests']:
        for key in test['samples']:
            receipt['samples'].append(dict(id=key,object_id='',plate_xy_mm=None,geometry_sha256=test['geometry_sha256'],
                step=dict(file='',sha256='')))
            form['samples'].append(dict(id=key,defect=None,reason='',readings=dict.fromkeys(order['family_definition']['readings'])))
    return receipt,form

def plan(request,out):
    order=seal(request);receipt,form=templates(order)
    out.mkdir(parents=True,exist_ok=True)
    require(not any(out.iterdir()),'choose an unused order folder')
    save(out/'order.json',order)
    save(out/'receipt.template.json',receipt)
    save(out/'observations.template.json',form)
    return dict(file=str(out/'order.json'),order_sha256=order['order_sha256'],specimens=len(form['samples']),
        instruction=order['family_definition']['instruction'],physical_release=False)
