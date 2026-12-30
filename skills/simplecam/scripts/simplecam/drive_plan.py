"""Before export, use accessible stock metadata and job envelopes to reject impossible drives."""
from pathlib import Path
from itertools import product
from math import radians,degrees
from statistics import median
from .common import require,key_by_id,digest,read,number
from .joint_features import ports_for,dot
from .intent import checked

def axial(case,ctx,link):
    parts=ctx['parts']
    pid,sep,port=link['shaft'].partition('::')
    p=parts[pid];root=Path(ctx.get('root','.'))
    ref=case.get('codesign',{}).get('kinematics',{}).get('interfaces',{}).get(pid,p.get('interface'))
    if not ref and p.get('file'):
        adjacent=(root/p['file']).with_name('interface.json')
        if adjacent.is_file():ref=str(adjacent)
    if not ref or not sep:return dict(status='unknown',reason='shaft_port_required')
    stock=key_by_id(ports_for(pid,p,ref,root))[port]
    require(stock['type']=='double_flat_output','not a double flat')
    op=key_by_id(case['fits'])
    for key,field in [('diameter_fit','diameter_mm'),('flat_fit','across_flats_mm')]:
        require(abs(stock[field]-op[link[key]]['values_mm'][1])<1.e-6,'stock dimension disagrees with drive fit')
    length=stock['projection_mm']-(stock.get('collar_projection_mm') or 0)
    require(length>0,'invalid stock work length')
    bound=length
    d=case.get('dfam',{})
    cells=[q['box_mm'] for q in d.get('spec',{}).get('functions',[]) if d.get('bindings',{}).get(q['id'])==link['hub']]
    fixed=bool(cells)
    if not fixed and 'envelope_mm' in link:cells=[link['envelope_mm']]
    data=dict(straight_mm=length,stock_sha256=stock['source_sha256'],interface_sha256=stock['interface_sha256'])
    if cells:
        direction=stock['axis'];base=dot(stock['origin_mm'],direction)
        points=[]
        for lo,hi in cells:
            require(len(lo)==len(hi)==3 and all(number(a)and number(b)and a<b for a,b in zip(lo,hi)),'invalid envelope')
            points.extend(dot(v,direction)-base for v in product(*zip(lo,hi)))
        lower,upper=min(points),max(points)
        drift=link['end_float_mm']
        def possible(x):return max(0,min(0,upper+x)-max(-length,lower+x))
        bound=min(length,possible(drift),possible(-drift))
        if fixed and 'envelope_mm' in link and link.get('envelope_mode','fixed')=='fixed':
            lo,hi=link['envelope_mm']
            require(len(lo)==len(hi)==3 and all(number(a)and number(b)and a<b for a,b in zip(lo,hi)),'invalid envelope')
            values=[dot(v,direction)-base for v in product(*zip(lo,hi))]
            lower,upper=max(lower,min(values)),min(upper,max(values))
            bound=min(bound,possible(drift),possible(-drift))
        data.update(projected_span_mm=[lower,upper],at_extremes_mm=[possible(-drift),possible(drift)])
    # A continuous straight socket which cannot swallow the collar must leave
    # space to move inward as well. At the outward extreme that space costs
    # a second stroke. No such bound is inferred for a relieved or unknown end.
    bore=op[link['diameter_fit']]['values_mm'][0]
    shoulder=stock.get('collar_diameter_mm')
    hard_limit=length
    if number(shoulder) and shoulder>bore+1.e-6 and (stock.get('collar_projection_mm') or 0)>0:
        hard_limit=max(0.,length-2*link['end_float_mm'])
        data.update(shoulder_limited_mm=hard_limit,required_stroke_mm=2*link['end_float_mm'],
                    max_symmetric_float_mm=max(0,(length-link['min_overlap_mm'])/2))
        bound=min(bound,hard_limit)
    conflict=bound+1.e-8<link['min_overlap_mm']
    advisory=link.get('envelope_mode','fixed')
    require(advisory in ('fixed','estimate'),'unknown envelope mode')
    hard=conflict and (advisory=='fixed' or fixed or hard_limit+1e-8<link['min_overlap_mm'])
    return dict(data,concept_bound=fixed,upper_mm=bound,required_mm=link['min_overlap_mm'],mode=advisory,
                status='blocked' if hard else 'unknown',reason='axial_window_empty' if hard else
                'confirm_envelope' if conflict else 'verify_depth_after_export',
                alternatives=['change_hub_extent','reduce_end_float','change_stop_location'] if conflict else [])

def trial_scope(case,ident):
    """Only straight printed sockets on an identified stock output; trial is not a global offset."""
    from .manufacture import rotation
    from .gauges import text_id,fingerprint
    link=key_by_id(case['dfma']['transmissions'])[ident]
    pt=key_by_id(case['parts'])
    h=pt[link['hub']];s=pt[link['shaft'].split('::')[0]]
    require(not h['stock'] and s['stock'] and fingerprint(s['sha256']) and rotation(h['rotation']),'identity')
    machine=case['machine']
    process={k:machine[k] for k in ('model','device_id','plate','nozzle_mm','layer_mm','preset_sha256')}
    require(all(text_id(process[k])for k in ('model','device_id','plate')) and fingerprint(process['preset_sha256'])
        and all(number(process[k]) and process[k]>0 for k in ('nozzle_mm','layer_mm')),'device scope')
    require(all(text_id(h[k])for k in ('material','lot','conditioning')),'lot and material')
    ops=key_by_id(case['fits'])
    fields=[]
    for name in ['diameter_fit','flat_fit']:
        f=ops[link[name]]
        require(f['parts']==[h['id'],s['id']],'drive trial owner')
        fields.append({k:f[k]for k in ('id','features','values_mm')})
    require(fingerprint(h['sha256']) and text_id(s['instance_id']),'identify actual hub STEP and shaft specimen')
    binding=dict(process=process,hub_step=h['sha256'],instance=s['instance_id'],hub={k:h[k]for k in ('id','material','rotation','lot','conditioning')},
                 stock=s['sha256'],shaft=link['shaft'],fits=fields,drive=ident,project=case['project'],
                 revision=case['revision'])
    return dict(scope=binding,scope_sha256=digest(binding))

def measured(case,ctx,link):
    """Conservative revision-local update. Width and diameter records cannot be mixed with round pins."""
    trial=case.get('drive_trials',{}).get(link['id'])
    if trial is None:return None
    ref=trial_scope(case,link['id'])
    root=Path(ctx.get('root','.'))
    from .gauges import clean_read
    from .common import sha
    parts=key_by_id(case['parts'])
    for member in (link['hub'],link['shaft'].split('::')[0]):
        item=parts[member]
        require(sha(root/item['file'])==item['sha256'],'changed STEP source')
    data=clean_read(checked(trial,root))
    require(data['schema']=='simplecam.flat-trial/1' and data['origin']=='observed' and
            data['scope_sha256']==ref['scope_sha256'] and data['cooled'] is True and data['as_printed'] is True and
            all(isinstance(data[k],str)and data[k].strip() for k in ('operator','instrument','run_id','date')),
            'unbound flat observations')
    require(checked(data['coupon'],root).stat().st_size>0 and data['coupon']['sha256']==ref['scope']['hub_step'],
            'as-built first article must match the tested hub')
    require(type(data['retries']) is int and data['retries']>=0,'record number of reprints')
    tol=data['uncertainty_mm']
    require(number(tol)and tol>0,'instrument uncertainty')
    samples=key_by_id(data['samples'])
    require(len(samples)>=3,'at least three different specimens')
    result={}
    for key,f in zip(['bore','opening'],ref['scope']['fits']):
        errors=[]
        for s in samples.values():
            values=s[key+'_mm']
            require(isinstance(values,list) and len(values)>=2 and all(number(x)and x>0 for x in values),
                    'two independent size readings per part')
            errors.extend(x-f['values_mm'][0] for x in values)
        result[key]=dict(median_bias_mm=median(errors),bounds_mm=[min(errors)-tol,max(errors)+tol],
                         absolute_mm=max(map(abs,errors))+tol)
    angles=[]
    for row in samples.values():
        require(row['outcome'] in ('smooth','tight','blocked','loose'),'fit outcome')
        if 'backlash_deg'in row:
            a=row['backlash_deg']
            require(number(a) and 0<=a<180,'invalid measured angle')
            angles.append(a)
    conflict=any(row['outcome']!='smooth'for row in samples.values()) or bool(angles and objective(link)
                      and max(angles)>objective(link))
    return dict(result,source_sha256=trial['sha256'],samples=len(samples),angles_deg=angles,
                retries=data['retries'],outcomes=[s['outcome']for s in samples.values()],
                required_nominal_adjustment_mm={k:-v['median_bias_mm'] for k,v in result.items()},
                scope_sha256=ref['scope_sha256'],conflict=conflict,run_id=data['run_id'],
                policy='widen_only_remeasure_after_revision',physical_release=False)

def objective(link):
    limits=[]
    if 'max_backlash_deg' in link:limits.append(link['max_backlash_deg'])
    if 'max_rim_travel_mm' in link:
        value=link['max_rim_travel_mm'];radius=link.get('output_radius_mm')
        require(number(value) and value>0 and number(radius) and radius>0,'wheel objective needs radius and positive arc')
        limits.append(degrees(value/radius))
    require(all(number(x) and 0<x<180 for x in limits),'invalid drive target')
    return min(limits,default=None)

def precheck(case,ctx,link,row):
    if row.get('model')!='double_flat':return
    projected=axial(case,ctx,link)
    row['axial']=projected
    if projected['reason'] in ('axial_window_empty','confirm_envelope'):
        row.pop('allowed_flat_mm',None)
        row.update(reason=projected['reason'])
        if projected['status']=='blocked':row.update(status='blocked')
        elif row['status']!='blocked':row.update(status='unknown')
    if row.get('observations',{}).get('conflict'):
        row.pop('allowed_flat_mm',None)
        row.update(status='blocked',reason='physical_trial_conflict')
    if link.get('output_radius_mm') and 'backlash_deg' in row['upper']:
        row['worst_rim_mm']=link['output_radius_mm']*radians(row['upper']['backlash_deg'])

def campaign(path):
    """Read the original, independent revision and untouched repeat. Never fit to the holdout."""
    path=Path(path).resolve();doc=read(path);rows=[];seen=set()
    require(doc['schema']=='simplecam.drive-series/1','series format')
    for role in ('original','candidate','holdout'):
        f=checked(doc[role],path.parent)
        c=read(f);key=doc['drive'];q=key_by_id(c['dfma']['transmissions'])[key]
        result=measured(c,dict(root=f.parent),q)
        require(result and result['run_id']not in seen and len(result['angles_deg'])==result['samples'],
                'independent build identities and reversal readings required')
        seen.add(result['run_id'])
        stamp=trial_scope(c,key)['scope']
        condition=digest([stamp[k] for k in ('project','process','instance','shaft','hub','stock')]+[q,c['machine']])
        if rows:require(rows[0]['condition']==condition,'changed test conditions')
        if role=='holdout':require(result['scope_sha256']==rows[1]['observed']['scope_sha256'],'holdout geometry changed')
        rows.append(dict(role=role,condition=condition,observed=result,step=stamp['hub_step'],
                         nominal=[x['values_mm'][0]for x in stamp['fits']]))
    a,b,h=[r['observed'] for r in rows]
    require(rows[0]['step']!=rows[1]['step'] and rows[0]['nominal']!=rows[1]['nominal'],'no dimensional change')
    return dict(runs=rows,holdout_shift_mm={k:h[k]['median_bias_mm']-b[k]['median_bias_mm']for k in ('opening','bore')},
                independent_change_deg=max(h['angles_deg'])-max(a['angles_deg']),
                ready_for_review=objective(q)!=None and not b['conflict'] and not h['conflict'],
                physical_release=False)
