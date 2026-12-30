"""Conservative, face-local review. Never remove a parent motion finding."""
from collections import Counter
import numpy as np
from .common import digest,item,key_by_id,number,require,STATES
from .fits import interval
from .geometry import vec
from .witnesses import support,witness


def working_flats(case,ctx,row):
    """Localize both first-stop edges to opposing bounded STEP flats in the home frame."""
    from .geometry import step_shape
    from math import sin,cos,radians,sqrt
    link=row['link']
    section=row['section']
    require(section['status']=='pass' and section['method']=='double_flat_prismatic_band'
            and row['nominal']['state']=='engaging','verified straight shaft and opening required')
    hub,shaft=link['hub'],link['shaft'].split('::')[0]
    require(section['sources']=={k:ctx['parts'][k]['sha256'] for k in (hub,shaft)},'stale section')
    table=key_by_id(case['fits'])
    opening,width=table[link['flat_fit']]['values_mm']
    diameter=table[link['diameter_fit']]['values_mm'][1]
    axis,n,origin=(np.asarray(section[k])for k in ('axis','flat_normal','origin_mm'))
    span=section['shaft_span_mm'],section['hub_span_mm']
    lo,hi=max(v[0]for v in span),min(v[1]for v in span)
    require(hi>lo,'no common band')
    p=origin+axis*(lo+hi)/2
    transverse=np.cross(axis,n)
    cache={};solids={k:step_shape(ctx['parts'][k],ctx['root'])for k in (hub,shaft)}
    def flat(key,point,normal):
        faces=support(key,solids[key],point,cache)
        ids=[i for i,v in faces.items() if normal@v>.999999]
        require(len(ids)==1,'missing or ambiguous working flat')
        return dict(part=key,face_one_based=ids[0],point_mm=point.tolist(),outward=normal.tolist())
    stops=[]
    for angle in row['nominal']['stops_deg']:
        a=radians(angle)
        s=-1 if a>=0 else 1
        for side in (-1,1):
            x,y=side*width/2,side*s*sqrt(diameter**2-width**2)/2
            q=x*cos(a)-y*sin(a)
            require(abs(q-side*opening/2)<1.e-6,'first stop inconsistent')
            stops.append(dict(angle_deg=angle,shaft_edge=flat(shaft,p+x*n+y*transverse,side*n),
                hub_face=flat(hub,p+q*n+(x*sin(a)+y*cos(a))*transverse,-side*n)))
    return dict(status='pass',mode='nominal_first_stop',motion=link['motion'],pair=[hub,link['shaft']],
                axial_band_mm=[lo,hi],origin_mm=origin.tolist(),axis=axis.tolist(),sources=section['sources'],
                first_contacts=stops,worst_overlap_mm=section['worst_overlap_mm'],
                torque_qualified=False,whole_pair_exempt=False)


def local_flat_witness(case,ctx,travel,kin,m,km,pair,work,fit):
    """Check this exact closest point, never infer permission at other locations."""
    cache=dict(models={},faces={})
    w,bodies=witness(case,dict(ctx,travel=travel,kinematics=kin),m,km,pair,cache)
    require(w['common_mm3']<=1.e-7 and matches(fit,bodies,w,cache),'nearest point off working faces')
    lo,hi=work['axial_band_mm']
    for (key,_,_),p in zip(bodies,(w['a_mm'],w['b_mm'])):
        pose=np.asarray(w['transforms'][key])
        pos=pose[:3,:3].T@(p-pose[:3,3])
        z=(pos-work['origin_mm'])@np.asarray(work['axis'])
        require(lo-1.e-6<=z<=hi+1.e-6,'contact outside common band')
    return dict(scope='single_witness',fit=fit['id'],witness=w)


def probes(feature):
    if 'point_mm' in feature:
        n=feature['normal']
        require(vec(feature['point_mm']) and vec(n) and abs(np.linalg.norm(n)-1)<1.e-6,
                'expected home point and unit outward normal')
        yield np.asarray(feature['point_mm']),np.asarray(n)
        return
    require(vec(feature['center']),'home centre')
    axis=feature.get('span',feature['axis'])
    require(axis in ('X','Y','Z'),'feature axis')
    direction=np.eye(3)['XYZ'.index(axis)]
    if 'mm' in feature:
        require(number(feature['mm']) and feature['mm']>0 and type(feature['hole'])is bool,'dimension')
        for side in (-1,1):
            yield feature['center']+direction*side*feature['mm']/2,direction*side*(-1 if feature['hole'] else 1)
    else:
        require(feature['inside'] in (-1,1),'face direction')
        yield np.asarray(feature['center']),-feature['inside']*direction


def matches(spec,bodies,w,cache,explicit=False):
    """Check both *same bounded faces* in home geometry. Pair names alone never qualify."""
    if w['normal'] is None:return False
    if spec.get('model')=='pair':
        feats=spec.get('features',[])
        if ([f.get('part')for f in feats]!=spec['parts'] or
            [f.get('mm')for f in feats]!=spec['values_mm'] or
            [f.get('hole')for f in feats]!=[True,False]):return False
    for i,(key,owner,base) in enumerate(bodies):
        near={f['ordinal']for f in w['faces'][i]if np.dot(f['outward'],w['normal'])*(1-2*i)>.9999}
        if not near:return False
        fields=[spec['faces'][spec['parts'].index(key)]] if explicit else [
            f for f in spec.get('features',[])if f['part']==owner]
        matched=False
        for field in fields:
            for p,n in probes(field):
                hits=[j for j,v in support(key,base,p,cache['faces']).items() if np.dot(n,v)>.9999]
                if len(hits)==1 and hits[0] in near:matched=True
        if not matched:return False
    return True


def advice(row,spec,ctx,table,cfg):
    gain=max(0.,-row['residual_mm'])
    result=dict(mode='review',auto_apply=False,minimum_gain_mm=gain,
                editable=[k for k in row['members']if not ctx['parts'][k]['stock']])
    kind=row['classification']
    if kind=='nominal_intersection':
        result.update(mode='isolate_collision',minimum_gain_mm=None)
    elif kind!='budget_exhausted' or not result['editable']:
        result['mode']='inspect'
    elif row.get('before_deflection_mm',0)>0:
        result['mode']='verify_loaded_direction'
    elif spec and spec.get('model')=='pair':
        dims=interval(spec,ctx['parts'],ctx['profile']['tolerances'],table,ctx.get('gauging'))
        result['fit_interval']=dims
        floor=dims['min_allowed_mm']; ceiling=dims['max_allowed_mm']
        # Widening a symmetric slot or bore by delta at fixed centre only
        # gains delta/2 on one side. Retain the loose-side functional limit.
        if (ceiling is not None and 'min_mm' in spec and spec['kind'] in ('slide','rotate','locate','avoid')
                and not spec.get('requires_profile') and not spec.get('hold')):
            lower=max(2*(gain+cfg.get('reserve_mm',0)),floor-dims['low'])
            upper=ceiling-dims['high']
            result.update(fit_id=spec['id'],minimum_diametral_change_mm=lower,
                          maximum_diametral_change_mm=upper,feasible=bool(upper>lower))
            if upper>lower:
                choices=[]
                for i,part in enumerate(spec['parts']):
                    if part not in result['editable']:continue
                    param=spec.get('parameter')
                    if param and (param['part']!=part or param['index']!=i):continue
                    limits=param.get('limits_mm') if param else None
                    value=spec['values_mm'][i]+(1-2*i)*(lower+upper)/2
                    if value>0 and (not limits or limits[0]<=value<=limits[1]):
                        choices.append(dict(part=part,field='hole' if i==0 else 'pin',candidate_mm=value))
                result.update(mode='conditional_dimensions' if choices else 'review',alternatives=choices)
            else:result['mode']='change_constraint_or_concept'
    return result


def examine(case,ctx,cfg,m,km,r,table,cache):
    pair=set(r['members'])
    pair_fits=[f for f in table.values() if set(f['parts'])==pair]
    groups=[f['id']for f in table.values() if pair<set(f['parts'])]
    links=[f['id']for f in case.get('assembly',{}).get('links',[]) if pair<=set(f['parts'])]
    scope=[s for s in cfg.get('rules',[]) if s['motion']==m['id'] and set(s['parts'])==set(r['parts'])]
    kind=r['classification']
    row=dict(motion=m['id'],phase='operate',parts=r['parts'],members=r['members'],classification=kind,
             at_q=r['at_q'],residual_mm=r['residual_mm'],intent='unresolved',fit_ids=[f['id'] for f in pair_fits],
             group_ids=groups,link_ids=links,matched_fit_ids=[],disposition='unknown',witness=None)
    row['issue_id']=digest([m['id'],sorted(r['parts']),row['phase']])
    action='定位两侧实际功能面、法向、作用阶段与允许接触区，保留原始运动风险。'
    try:
        w,bodies=witness(case,ctx,m,km,r,cache)
        row.update(witness=w,at_q=w['at_q'],gap_mm=w['gap_mm'])
        matched=[]
        for op in pair_fits:
            source=op.get('source_hashes',{})
            if source and source!={k:ctx['parts'][k]['sha256']for k in pair}:continue
            if op['model'] not in ('chain','pair'):continue
            if matches(op,bodies,w,cache):matched.append(op)
        row['matched_fit_ids']=[f['id'] for f in matched]
        rule_hits=[s for s in scope if matches(s,bodies,w,cache,True)]
        require(len(rule_hits)<=1,'ambiguous contact rules')
        spec=matched[0] if len(matched)==1 else None
        row['mapping']='face' if spec else 'owner_only' if pair_fits else 'group_only' if links or groups else 'missing'
        if spec:row['intent']=spec['kind']
        if rule_hits:
            rule=rule_hits[0]
            row.update(intent=rule['kind'],mapping='explicit_face',rule_id=rule['id'])
            lo=w['gap_mm']-r['budget_mm']
            hi=w['gap_mm']+r['budget_mm']
            margin=min(lo-rule['min_mm'],rule['max_mm']-hi)
            row['local_rule']=dict(low_mm=lo,high_mm=hi,min_mm=rule['min_mm'],max_mm=rule['max_mm'],
                                   margin_mm=margin,scope='single_witness',within=margin>=0)
        row['proposal']=advice(r,spec,ctx,table,cfg)
        # A local feature does not justify globally exempting two parts.
        if kind=='nominal_intersection' or (w['common_mm3']>1.e-7 and kind!='nominal_thread'):
            row['disposition']='blocked'
            action='核对正交量与该位置机构约束。不可用合法接触豁免其它穿透。'
        elif kind in ('missing_inputs','between_samples','nominal_thread'):
            action='补齐误差、工况、运动区间或实物螺纹证据。'
        elif scope and not rule_hits:
            action='声明的功能面与本次最短距离见证不一致，复核局部坐标和其它可能接触。'
        elif rule_hits and row['local_rule']['margin_mm']<0:
            row['disposition']='blocked'
            action='局部公差上下限超出声明，复查定位和保持要求。'
        elif kind=='budget_exhausted':
            row['disposition']='warning' if spec or rule_hits else 'unknown'
            if row['proposal']['mode']=='verify_loaded_direction':
                action='在相同运动姿态复核接触面相对法向变形，确认轴向游隙。'
            elif row['proposal']['mode']=='conditional_dimensions':
                action='仅在对称、中心不动时试算单件候选，复验载荷、松侧和全行程。'
            elif row['proposal']['mode']=='change_constraint_or_concept':
                action='维持松侧上限时无严格正余量区间，复查工艺、形位或连接方式。'
            elif spec:action='已匹配本处功能面，补足配合限值及工艺实测，复验全部同距离区域。'
        else:
            row['disposition']='warning'
            action='单个局部位置不能证明其它位置和运动阶段。'
    except Exception as exc:
        row['error']=type(exc).__name__+' '+str(exc)[:200]
        if kind=='nominal_intersection':row['disposition']='blocked'
    row['action']=action
    return row


def analyze(case,ctx):
    cfg=case.get('closure',{}).get('contacts',{})
    table=key_by_id(case.get('fits',[]))
    travel=ctx['travel']
    motions=key_by_id(ctx['kinematics']['motions'])
    rules=key_by_id(cfg.get('rules',[]))
    reserve=cfg.get('reserve_mm',0)
    require(number(reserve) and reserve>=0,'invalid additional relief reserve')
    for v in rules.values():
        require(v.get('phase','operate')=='operate' and v['motion'] in motions and len(v['parts'])==2
                and len(set(v['parts']))==2 and len(v['faces'])==2 and v['kind'] in
                ('locate','slide','rotate','clamp','avoid','seat','stop','contact')
                and number(v['min_mm']) and number(v['max_mm']) and v['min_mm']<=v['max_mm'],'contact rule')
    rows=[];findings=[]
    for m in travel['motions']:
        km=motions[m['id']]
        require(m['input_sha256']==digest(km),'stale travel motion')
        cache=dict(models={},faces={})
        for r in m['pairs']:
            if r['classification'] in ('bounded','rigid_interface') and not any(
                    v['motion']==m['id'] and set(v['parts'])==set(r['parts'])for v in rules.values()):continue
            row=examine(case,ctx,cfg,m,km,r,table,cache)
            rows.append(row)
            detail=f"{' / '.join(row['parts'])} @ {row['at_q']} {m['unit']}  {row['mapping'] if 'mapping'in row else row.get('error','')}"
            findings.append(item('operate',row['issue_id'],row['disposition'],'contact.'+row['classification'],
                                 detail,row['action'],parts=row['members'],pair=row['parts'],witness=row['witness']))
    for ident in rules.keys()-{x.get('rule_id')for x in rows}:
        findings.append(item('operate',ident,'unknown','contact.unmatched','未确认所指定的两侧接触面。','核对实例、运动、输出端口及两侧的面定位点。'))
    if travel.get('status')=='unknown' and not any(f['status']=='unknown'for f in findings):
        findings.append(item('operate','@contacts','unknown','contact.coverage','行程覆盖不完整。','回查缺失运动或几何。'))
    if not findings:
        ok=bool(travel['motions']) and travel.get('status')=='pass'
        findings.append(item('operate','@contacts','pass' if ok else 'unknown','contact.coverage',
                         '已检查的运动没有待定位对。' if ok else '运动检查未完成。','保留固定连接、装入及保持检查。'))
    return dict(schema='simplecam.contacts/1',physical_release=False,pairs=rows,
                counts=dict(Counter(x.get('mapping','unresolved')for x in rows)),
                status=max((f['status']for f in findings),key=STATES.index),findings=findings)
