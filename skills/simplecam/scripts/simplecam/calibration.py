"""Empirical, scoped upper deviations for screening. No model-wide compensation."""
from collections import defaultdict
from statistics import median
from .common import digest,number,item,read,require,sha,STATES


def scope(machine,p,op):
    return dict(device={k:machine.get(k)for k in
                ('model','device_id','process','nozzle_mm','layer_mm','plate','preset_sha256')},
                material=p.get('material'),lot=p.get('lot'),rotation=p.get('rotation'),
                process=machine.get('process','fdm'),conditioning=p.get('conditioning'),
                feature=op['feature'],axis=op['axis'],nominal_mm=op['nominal_mm'],metric=op['metric'])


def analyze(case,ctx):
    cfg=case['closure']['calibration']
    rows=[];tasks=[];bounds={};ids=set()
    records=defaultdict(list)
    if cfg.get('source'):
        ref=cfg['source'];path=ctx['root']/ref['file']
        require(sha(path)==ref['sha256'],'measurement source changed')
        doc=read(path)
        require(doc['schema']=='simplecam.observations/1','observations version')
        for x in doc['readings']:
            require(x['id'] and x['id']not in ids,'duplicate reading')
            ids.add(x['id']);records[x['scope_sha256']].append(x)
    n=cfg.get('min_specimens',3)
    require(type(n)is int and n>=2,'minimum independent specimens')
    for op in cfg.get('targets',[]):
        key=op['part'];p=ctx['parts'][key]
        require(not p['stock'] and op['axis']in ('X','Y','Z') and op['feature'] and
                op['metric']in ('face','diameter','position') and number(op['nominal_mm']) and op['nominal_mm']>0,
                'calibration target or metric')
        group=scope(case['machine'],p,op)
        h=digest(group); obs=records[h]
        req=dict(part=key,scope=group,scope_sha256=h,minimum_specimens=n,
                 expected_fields=['id','specimen','measured_mm','instrument_uncertainty_mm','scope_sha256'])
        tasks.append(req)
        missing=[k for k,v in group['device'].items() if not v and k!='process']
        fingerprint=group['device']['preset_sha256']
        if fingerprint and (len(fingerprint)!=64 or any(c not in '0123456789abcdef' for c in fingerprint)):
            missing.append('preset_sha256')
        missing.extend(k for k in ['material','lot','rotation']if not group[k])
        req['missing']=missing
        req['readings']=len(obs)
        action='按相同工艺、方向和批次打印量规，记录量具误差和独立样本。'
        if missing or len(set(z['specimen']for z in obs if z['specimen']))<n:
            rows.append(item('fit',key,'unknown','calibration.pending','实测范围不完整或独立试片不足。',action,parts=[key],scope=h))
            continue
        require(len(set(z['specimen']for z in obs))==len(obs) and all(z['specimen'] for z in obs),
                'supply one independent reading per specimen')
        require(all(number(x['measured_mm']) and x['measured_mm']>=0 and number(x['instrument_uncertainty_mm'])
                    and x['instrument_uncertainty_mm']>=0 for x in obs),'invalid measurement')
        delta=[z['measured_mm']-op['nominal_mm'] for z in obs]
        upper=max(abs(d)+z['instrument_uncertainty_mm']for d,z in zip(delta,obs))
        req.update(typical_bias_mm=median(delta),observed_bound_mm=upper,range_mm=[min(delta),max(delta)])
        if cfg.get('apply_conservative') is True:
            # Widen only for this member and operation. Do not transfer a hole error to every other part.
            terms=bounds.setdefault(key,{})
            field='position_mm' if op['metric']=='position' else 'surface_mm'
            terms[field]=max(terms.get(field,0),upper)
        rows.append(item('fit',key,'warning','calibration.observed',f'样本最大偏差含量具误差 {upper:.4f} mm。',
            '复核同方向首件，样本极值不保证批量上界。',parts=[key],scope=h))
    if not tasks:
        rows.append(item('fit','@calibration','unknown','calibration.pending','缺少实测目标。','列出需校准的工艺和特征。'))
    return dict(status=max((x['status']for x in rows),key=STATES.index),findings=rows,targets=tasks,
                process_evidence=ctx.get('gauging'),
                overrides=bounds,unused_scopes=sorted(set(records)-{t['scope_sha256']for t in tasks}))


def apply(travel,profile,result):
    t=profile.get('tolerances',{})
    for part,terms in result['overrides'].items():
        local=travel.setdefault('parts',{}).setdefault(part,{})
        for key,v in terms.items():
            if key=='surface_mm':
                if key not in local and 'printed' not in t:continue
                v=max(v,t.get('printed',0),t.get('face',0))
            local[key]=max(v,local.get(key,0))
