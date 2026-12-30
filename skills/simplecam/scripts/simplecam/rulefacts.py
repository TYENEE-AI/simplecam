"""Consolidate evidence without equating a CAD face, a whole hole and an assembly clearance."""
import math
from .common import item,digest,number,require,key_by_id
from .geometry import vec

def plate_context(case,ctx):
    slicing=case.get('closure',{}).get('slicing',{})
    actual={p['id']:p for p in ctx.get('results',{}).get('slicing',{}).get('plates',[])}
    mapping={};findings=[]
    maximum=ctx['profile']['limits']
    for plate in slicing.get('plates',[]):
        k=plate['id'];preset=plate.get('preset',slicing.get('preset',{}))
        recipe=dict(plate=preset.get('bed_type'),preset_sha256=digest(preset),support=preset.get('support'))
        if plate.get('role','production')=='production':
            for p in plate.get('parts',[]):
                if p['id']in mapping:mapping[p['id']]={}
                else:mapping[p['id']]=recipe
        def thermal(label,values,high):
            if not high or values is None:return
            if not isinstance(values,list):values=str(values).replace(';',',').split(',')
            try:
                numbers=list(map(float,values))
                if not numbers or not all(map(math.isfinite,numbers)):raise ValueError
            except (TypeError,ValueError):
                status='unknown';why='温度字段无法核实'
            else:
                if max(numbers)<=high:return
                status='blocked';why=f'最高设定 {max(numbers):g} °C 超过设备上限 {high:g} °C'
            findings.append(item('make',k,status,'device.thermal',label+' '+why,'核对设备上限及首层和常规工艺。',
                parts=[p['id']for p in plate.get('parts',[])],issue_id=label))
        for key in ('nozzle_c','bed_c'):
            for field in (key,'initial_'+key):thermal(field,preset.get(field),maximum.get('max_'+key))
        for path in actual.get(k,{}).get('paths',[]):
            for key,field in [('nozzle_c','nozzle_temperature'),('bed_c',preset.get('bed_temperature_field','bed_temperature'))]:
                for suffix in ('','_initial_layer'):
                    name=field+suffix
                    thermal('slice.'+name,path.get('observed',{}).get(name),maximum.get('max_'+key))
    return mapping,findings

def identity(holes,local,fits,part):
    """Collinear disjoint strips may belong to one functional hole. Keep ambiguous matches open."""
    from .manufacture import rotation
    result=[]
    def dot(a,b):return sum(x*y for x,y in zip(a,b))
    def along(h,point,direction,diam):
        if not(vec(point) and vec(direction) and number(diam)):return False
        u=h['axis'];origin=h['ends_mm'][0]
        v=[x-y for x,y in zip(point,origin)]
        return (abs(diam-h['diameter_mm'])<1e-4 and abs(abs(dot(u,direction))-1)<1e-6
                and math.dist(v,[dot(v,u)*x for x in u])<1e-4)
    matrix=part.get('matrix_mm')
    pose=part.get('rotation')
    if matrix and len(matrix)==4 and pose and rotation(pose) and rotation([v[:3] for v in matrix[:3]]):
        # assembly -> inverse occurrence -> oriented STEP
        def convert(v):return [dot(row,[dot(col,v) for col in zip(*matrix[:3])][:3])for row in pose]
        targets=[]
        for op in fits:
            for f in op.get('features',[]):
                if (f.get('part')!=part['id'] or not f.get('hole') or not vec(f.get('center'))
                      or f.get('axis')not in ('X','Y','Z')):continue
                targets.append((op['id'],convert([a-row[3]for a,row in zip(f['center'],matrix)]),
                    convert([int(k==f['axis'])for k in 'XYZ']),f['mm']))
    else:targets=[]
    for h in local:
        indices=[]
        for i,b in enumerate(holes):
            p=b.get('xyz');length=b.get('depth_mm')
            if along(h,p,b.get('axis'),b.get('diameter_mm'))and number(length):
                # CAD xyz denotes the middle of the measured span, not the entry.
                if all(abs(dot([a-b for a,b in zip(x,p)],h['axis']))<=length/2+1.e-4 for x in h['ends_mm']):
                    indices.append(i)
        matches=[]
        for k,c,u,d in targets:
            if along(h,c,u,d)and sum(math.dist(c,v)for v in h['ends_mm'])<=h['length_mm']+1e-4:
                matches.append(k)
        result.append(dict(faces=h['faces'],diameter_mm=h['diameter_mm'],ends_mm=h['ends_mm'],
                    external_indices=indices,unique_external=len(indices)==1,fit_candidates=sorted(set(matches))))
    return result

def declarations(part,specs,rows):
    """One fact per declared feature. Part minima can also be named for the CAD owner."""
    from .process_tests import validate_feature
    features={};pid=part['id']
    minima={k:part[k] for k in ('wall_mm','floor_mm') if k in part}
    def conflict(key):
        rows.append(item('make',pid,'blocked','rule.declaration_conflict',
            '同一特征的声明不一致，或局部尺寸小于声明的整件最小值。',
            '从同版设计工单核对特征、单位、整件极值和局部值。',parts=[pid],issue_id=key))
    fields=part.get('manufacturing',[])
    require(isinstance(fields,list),'expected manufacturing array')
    for feature in fields:
        key=feature['id'];metric=feature['metric'];value=feature.get('value')
        require(isinstance(key,str) and key.strip() and metric in specs and feature.get('unit')==specs[metric]['unit']
                and (value is None or number(value)), 'feature identity, unit or value')
        require(all(type(feature.get(k,False))is bool for k in ('critical','whole_part')),'feature flags')
        validate_feature(feature)
        if key in features:
            if features[key]!=feature:conflict(key)
            continue
        features[key]=feature
        if feature.get('whole_part') and value is not None and metric in ('wall_mm','floor_mm'):
            if metric in minima and value!=minima[metric]:conflict(key)
            minima.setdefault(metric,value)
    for feature in features.values():
        metric=feature['metric'];value=feature.get('value')
        if not feature.get('whole_part') and metric in minima and value is not None and value<minima[metric]:
            conflict(feature['id'])
    return features

def collect(case,ctx,specs):
    profile=ctx['profile'];meta,rows=plate_context(case,ctx)
    local=key_by_id(ctx.get('results',{}).get('localcheck',{}).get('parts',[]))
    facts=[];external={};links={}
    for part in ctx['parts'].values():
        if part['stock']:continue
        k=part['id']
        attrs={a:profile.get(a)for a in ('process','model','nozzle_mm','layer_mm','device_id','plate','preset_sha256')}
        attrs.update({a:part.get(a)for a in ('material','lot','conditioning','role')})
        attrs.update(part=k,**meta.get(k,{}))
        for name in ('assembly_mode','duty'):
            if name in part:attrs[name]=part[name]
        if 'assembly_mode'in attrs:require(attrs['assembly_mode']in ('in_place','separate'),'assembly mode')
        if 'duty'in attrs:require(isinstance(attrs['duty'],str)and attrs['duty'].strip(),'duty')
        if 'support'not in attrs and 'support'in part:
            require(type(part['support'])is bool,'declared support')
            attrs['support']=part['support']
        if k not in meta:
            for field in ('plate','preset_sha256'):
                if part.get('planned_'+field):attrs[field]=part['planned_'+field]
        def add(metric,value,method,coverage=None,*,feature=None,direction=None,witness=None):
            require(value is None or number(value),'nonfinite measurement '+metric)
            facts.append(dict(metric=metric,value=value,unit=specs[metric]['unit'],method=method,
                coverage=coverage or ('measured'if value is not None else 'missing'),
                context=dict(attrs,feature=feature,direction=direction),witness=witness))
        features=declarations(part,specs,rows)
        for key in ('wall_mm','floor_mm'):
            if key in part and not any(d.get('whole_part') and d['metric']==key and d.get('value')==part[key]
                                       for d in features.values()):
                add(key,part[key],'declaration')
        for feature in features.values():
            metric=feature['metric']
            if metric=='in_place_mm':
                require(attrs.get('assembly_mode')=='in_place','do not mix printed-in-place gaps and assembled pairs')
            add(metric,feature.get('value'),'declaration',feature=feature['id'],direction=feature.get('direction'))
        for binding in ctx.get('process_tests',{}).get('bindings',[]):
            if binding['part']==k and 'screening_bore_mm' in binding:
                # A coupon can expose risk, never discharge a part geometry obligation.
                for metric in (['bore_mm','horizontal_bore_mm'] if binding['family']=='horizontal_bore' else ['bore_mm']):
                    add(metric,binding['screening_bore_mm'],'trial','screen_only',
                        feature=binding['feature'],witness=binding['id'])
        receipt=ctx.get('oriented_dfm',{}).get(k)
        m=receipt['data'] if receipt else {}
        def items(name):return m.get(name,{}).get('items',[])
        def extreme(metric,values,method='STEP',coverage=None):
            if any(not number(v)for v,w in values):coverage='incomplete'
            values=[(v,w)for v,w in values if number(v)]
            if values:
                chosen=min if specs[metric]['op']=='min' else max
                v,w=chosen(values,key=lambda x:x[0]);add(metric,v,method,coverage,witness=w)
        if receipt:
            rules=m['rules'];outcomes=[]
            for o in rules.get('outcomes',[]):
                coverage=('disabled' if o['status']=='not_evaluated'else
                    'incomplete'if o.get('unmeasured')or o['status']not in ('passed','failed')else
                    'measured' if o.get('evaluated',0)>0 else 'no_features')
                outcomes.append(dict({a:o.get(a)for a in ('rule','op','limit','unit','source','severity','evaluated','unmeasured')},
                    coverage=coverage,verdict=o['status']if coverage=='measured'else None))
            external[k]=dict(engine=receipt['engine'],sha256=receipt['sha256'],version=rules.get('version'),outcomes=outcomes)
            def scope(*checks):
                return 'incomplete' if m.get('partial') or any(o['coverage']=='incomplete'
                    and o['rule'] in checks for o in outcomes)else None
            for lying,key in ((False,'wall_mm'),(True,'floor_mm')):
                extreme(key,[(s.get('thickness_mm'),s.get('location'))for s in items('wall_thickness')
                    if s.get('lying')is lying],
                    coverage=scope('printing.skin_layer','printing.skin_layers')if lying
                        else scope('printing.wall_supported','printing.wall_unsupported','printing.wall'))
            for metric,family,field in [('slope_deg','overhangs','angle_deg'),('cusp_mm','stair_stepping','cusp_mm'),
                    ('slot_mm','gaps','gap_mm')]:
                extreme(metric,[(s.get(field),s.get('location'))for s in items(family)],
                    coverage=scope({'slot_mm':'printing.gap','slope_deg':'printing.overhang_angle'}.get(metric)))
            add('support_mm3',m.get('support_volume',{}).get('estimated_support_volume_mm3'),'STEP',scope())
        if k not in local:continue
        r=local[k];feat=r.get('features',{});bores=[b for b in feat.get('bores',[]) if not b.get('center_solid')]
        links[k]=identity(items('holes'),bores,case.get('fits',[]),part)
        for metric,tbl,key in [('bore_mm',bores,'diameter_mm'),
                ('horizontal_bore_mm',[b for b in bores if b['horizontal']],'diameter_mm'),
                ('pin_mm',feat.get('pins',[]),'diameter_mm'),('pin_ratio',feat.get('pins',[]),'length_diameter_ratio')]:
            extreme(metric,[(b.get(key),b['faces']) for b in tbl],'local')
        b=r['bridges'];w=b['samples']
        cov='incomplete' if b['untested'] or b['without_proven_lands'] else None
        extreme('bridge_mm',[(s['span_mm'],s['surface_mm'])for s in w],'local',cov)
        extreme('anchor_mm',[(min(s['anchor_mm']),s['surface_mm'])for s in w],'local',cov)
        bed=r['footprint'];area=bed['area_mm2']
        for tag in ('bed_mm2','large_bed_mm2'):add(tag,area,'local')
        add('tip_mm',bed.get('margin_mm'),'local')
        if area>0 and r.get('bounds_mm'):
            lo,hi=r['bounds_mm'];add('aspect',(hi[2]-lo[2])/math.sqrt(area),'local')
    return facts,external,links,rows
