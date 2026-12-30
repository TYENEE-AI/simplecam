"""Demand-driven process coupons. Only owner-bound local observations affect screening."""
from pathlib import Path
import math
from .common import digest,item,key_by_id,number,require,sha
from .gauges import clean_read,text_id
from .process_orders import FAMILIES,plan,seal
from .process_records import bind,inventory,publish

DECLARED_FAMILIES={'bridge_mm':'bridge','horizontal_bore_mm':'horizontal_bore',
                   'slope_deg':'overhang','wall_mm':'wall'}

def validate_feature(field):
    family=DECLARED_FAMILIES.get(field['metric'])
    if not family:return
    axis=field.get('axis_deg');params=field.get('parameters',{})
    require(axis is None or number(axis) and 0<=axis<360,'coupon azimuth')
    require(isinstance(params,dict) and set(params)<=set(FAMILIES[family]['parameters']) and
            all(number(v) and v>0 for v in params.values()),'coupon dimensions')

def register(subparsers):
    for cmd,params,fn in (
        ('plan',['request','--out'],lambda a:plan(clean_read(a.request),a.out)),
        ('bind',['order','receipt','--out'],lambda a:bind(a.order,a.receipt,a.out)),
        ('record',['order','receipt','observations','--library'],lambda a:publish(a.order,a.receipt,a.observations,a.library)),
        ('library',['--library'],lambda a:inventory(a.library))):
        parser=subparsers.add_parser('process-'+cmd)
        for name in params:parser.add_argument(name,type=Path,**({'required':True} if name.startswith('--') else {}))
        parser.set_defaults(process_handler=fn)

def dispatch(args):
    return args.process_handler(args)

def _plates(case):
    return {m['id']:(p,m) for p in case.get('closure',{}).get('slicing',{}).get('plates',[])
            if p.get('role','production')=='production' for m in p.get('parts',[])}

def _check_target(t,p,machine,plate,scope,root):
    require(p.get('stock') is False and not p.get('display_only') and text_id(t['owner']) and text_id(t['feature'])
            and t['part_sha256']==digest(p),'stock, unreviewed or stale process target')
    require(machine.get('process','fdm')=='fdm' and all(machine.get(k)==scope[k]
        for k in ('model','device_id','nozzle_mm','layer_mm')),'different printer or setup')
    require(p.get('process_scope_sha256')==digest(scope)and all(p.get(k)==scope[k]
        for k in ('material','lot','conditioning')),'process, spool or conditioning differs')
    if p.get('file'):
        require(plate,'matching production plate required')
        q,member=plate
        require(t['plate_sha256']==digest(q) and member['rotation']==p['rotation']
                and p['sha256']==member['source_sha256']==sha(root/p['file']),'different source or pose')
        require(all(sha(root/z['file'])==z['sha256']for z in (q['input'],q['slice'],member['stl'])),'different production file')
        require(q['preset'].get('support')is False and q['materials']==[scope['material']]
                and q['preset']['bed_type']==scope['plate']and digest(q['preset'])==scope['preset_sha256'],
                'unsupported or different production prescription')
    else:
        require(p.get('planned_plate')==scope['plate'] and p.get('planned_preset_sha256')==scope['preset_sha256']
                and p.get('support')is False,'need planned unsupported process')

def apply(case,ctx):
    cfg=case.get('process_tests',{})
    work=ctx['process_tests']=dict(schema='simplecam.applied-process/1',bindings=[],findings=[],physical_release=False)
    targets=key_by_id(cfg.get('targets',[]))
    if not targets:return work
    root=Path(ctx.get('root','.'))
    groups={}
    if cfg.get('library'):
        inv=inventory(root/cfg['library'])
        require(cfg.get('inventory_sha256')==inv['inventory_sha256'],'rebind current process inventory')
        groups={g['key']:g for g in inv['groups']}
        work['inventory_sha256']=inv['inventory_sha256']
    plates=_plates(case)
    for key,t in targets.items():
        pid=t['part'];request=t['request'];f=request['family']
        order=seal(request)
        require(len(request['levels'])==1,'one level per physical target')
        _check_target(t,ctx['parts'][pid],case['machine'],plates.get(pid,()),request['scope'],root)
        config=dict(family=f,scope=request['scope'],axis_deg=request['axis_deg'],
                    parameters=order['parameters'],level=request['levels'][0])
        group=groups.get(digest(config))
        limit=request['acceptance'][FAMILIES[f]['limit']]
        bound=(group or {}).get('bound_mm')
        status='unknown'
        if group:
            good=not group['defects'] and bound is not None and (bound>=limit if f=='wall'else bound<=limit)
            status='warning' if not good else ('pass' if group['specimens']>=request.get('repeat',3) else 'unknown')
        row=dict(**config,id=key,part=pid,feature=t['feature'],owner=t['owner'],status=status,
                 bound_mm=bound,acceptance=request['acceptance'],records=(group or {}).get('records',[]))
        if bound is not None and f in ('foot','horizontal_bore'):
            row['screening_bore_mm']=max(0.,config['level']-bound*(2 if f=='foot'else 1))
        work['bindings'].append(row)
        work['findings'].append(item('retain' if f=='snap_cycle'else 'make',pid,status,'process_test.'+f,
            FAMILIES[f]['title']+' · '+t['feature']+' · '+{'pass':'试片筛查满足要求','warning':'有失效或余量不足','unknown':'缺少匹配试片'}[status],
            '复核同工况首件，不改变设计裕量。' if status=='pass'else '按工单试验或复核失效并调整方案。',
            issue_id=key,parts=[pid],scope=digest(config)))
    return work

def analyze(case,ctx,findings=None,*,decisions=None):
    base=ctx.get('process_tests') or apply(case,ctx)
    work=dict(base,requests=[])
    machine=case['machine']
    if machine.get('process','fdm')!='fdm':return work
    groups={}
    parts=ctx['parts']
    plates=_plates(case)
    results=ctx.get('results')or{}
    rows=ctx.get('findings',[])if findings is None else findings
    # Only exact, owner-approved evidence can suppress an explicit request.
    target=key_by_id(case.get('process_tests',{}).get('targets',[]))
    for b in work['bindings']:
        if b['status']=='unknown':
            work['requests'].append(dict(family=b['family'],id=b['id'],parts=[b['part']],
                reason='missing_observations',request=target[b['id']]['request'],owner=b['owner']))
    def suggest(pid,f,x,source,axis=None,*,declared=None,**params):
        p=parts.get(pid)
        if not p or p.get('stock') is not False or p.get('display_only'):return
        if x is not None:
            if not number(x)or x<=0:return
            if declared is None:x=round(x,6)
        if declared is None and axis is not None:axis=round(axis,6)%360
        plate,_=plates.get(pid,({},{}))
        preset=plate.get('preset',{})
        defaults=FAMILIES[f]
        cfg={**defaults['parameters'],**params}
        # A fully scoped owner request (including one awaiting measurements)
        # takes precedence over a second generic request for the identical test.
        if any(b['part']==pid and b['feature']==source and b['family']==f and b['parameters']==cfg
               and b['level']==x and b['axis_deg']==axis for b in work['bindings']):return
        scope={k:machine.get(k)for k in ('model','nozzle_mm','layer_mm','device_id')}
        scope.update(process='fdm',material=p.get('material'),plate=preset.get('bed_type',p.get('planned_plate')),
            nozzle_c=preset.get('nozzle_c'),bed_c=preset.get('bed_c'),lot=p.get('lot'),conditioning=p.get('conditioning'),
            speed_mm_s=None,fan_pct=None,flow_ratio=None,environment=None,support=False,
            preset_sha256=(digest(preset) if preset.get('support')is False else p.get('planned_preset_sha256')))
        # Do not silently relabel a supported production plate as an unsupported coupon.
        alternative=preset.get('support',p.get('support'))is True
        if alternative:scope['preset_sha256']=None
        identity=[f,scope,axis,cfg,alternative]
        if p.get('process_scope_sha256') or (declared and declared.get('direction')):
            identity.extend([p.get('process_scope_sha256'),(declared or {}).get('direction')])
        key=digest(identity)
        if key not in groups:
            req=dict(family=f,scope=scope,levels=[],parameters=cfg,axis_deg=axis,
                     acceptance={defaults['limit']:None},repeat=3)
            groups[key]=dict(family=f,id=key,parts=[],sources=[],request=req,
                reason='unsupported_alternative'if alternative else 'process_evidence_needed',
                owner='design + process',instruction=defaults['instruction'])
        group=groups[key]
        if pid not in group['parts']:group['parts'].append(pid)
        if x is not None and x not in group['request']['levels']:group['request']['levels'].append(x)
        reference=dict(part=pid,feature=source,level=x)
        if reference not in group['sources']:group['sources'].append(reference)
    seen=set();solid_centres=set()
    for plate in (ctx.get('deposition')or{}).get('plates',[]):
        for p in plate.get('parts',[]):
            pid=p['id']
            for feat in p.get('features',[]):
                if (feat.get('kind')=='bore' and feat.get('faces') and
                        (feat.get('design_at_center')is True or feat.get('reason')=='design_center_solid')):
                    solid_centres.add((pid,tuple(sorted(feat['faces']))))
            for b in p.get('bridges',[]):
                path=b.get('path')
                if not path or path.get('kind')!='Bridge' or path.get('span_mm',0)<=.05 or path.get('support_overlap')is not False:continue
                if b.get('status')=='pass':continue
                if not all(number(a)and a>0 for a in path.get('anchor_mm',[])) or len(path.get('anchor_mm',[]))!=2:continue
                seen.add(pid)
                suggest(pid,'bridge',path['span_mm'],'path/'+str(path['line']),path['angle_deg'],
                        anchor_a_mm=round(path['anchor_mm'][0],6),anchor_b_mm=round(path['anchor_mm'][1],6))
    local=case.get('closure',{}).get('localcheck',{})
    for p in results.get('localcheck',{}).get('parts',[]):
        pid=p['id']
        _,member=plates.get(pid,({},{}))
        layout=member.get('layout_rotation',[[1,0,0],[0,1,0],[0,0,1]])
        def azimuth(v):
            x,y,z=[sum(v[i]*layout[i][j]for i in range(3))for j in range(3)]
            return math.degrees(math.atan2(y,x))%180 if abs(z)<1e-6 else None
        for i,h in enumerate(p.get('features',{}).get('bores',[])):
            # A full cylindrical face can surround solid material (e.g. a recessed ring).
            if h.get('center_solid')is True or (pid,tuple(sorted(h.get('faces',[]))))in solid_centres:continue
            if h['horizontal']:
                suggest(pid,'horizontal_bore',h['diameter_mm'],'bore/'+str(i),azimuth(h['axis']),depth_mm=round(h['length_mm'],6))
            elif h['bed_entry']and 'first_layer_growth_mm'not in local:
                suggest(pid,'foot',h['diameter_mm'],'bore/'+str(i),0)
        b=p.get('bridges',{})
        if pid not in seen and (not b.get('limit_mm') or not b.get('anchor_min_mm')):
            # A representative longest geometric candidate. The slicer's direction still has to be checked.
            longest=max(b.get('samples',[]),key=lambda z:z['span_mm'],default=None)
            if longest:
                suggest(pid,'bridge',longest['span_mm'],'geometry/'+str(longest['layer']),
                        azimuth([1,0,0]if longest['axis']=='X'else [0,1,0]),
                        anchor_a_mm=round(longest['anchor_mm'][0],6),anchor_b_mm=round(longest['anchor_mm'][1],6))
        for a in ('X','Y'):
            if p.get(a,{}).get('thin'):
                suggest(pid,'wall',p[a].get('minimum_mm'),'scan/'+a,azimuth([0,1,0]if a=='X'else [1,0,0]))
    if decisions is None:
        # Isolated use without a rule pass keeps the original wall screen.
        for pid,p in parts.items():
            if p.get('wall_mm') and p['wall_mm']< (ctx['profile'].get('wall_screen_mm')or 0):
                suggest(pid,'wall',p['wall_mm'],'wall_mm')
    else:
        conflicts={(r['target'],r.get('issue_id'))for r in rows if r['code']=='rule.declaration_conflict'}
        for d in decisions:
            if d['method']!='declaration' or (d['part'],d.get('feature')) in conflicts:continue
            family=DECLARED_FAMILIES.get(d['id'])
            if not family or 'metric' in d:continue  # skip named rule IDs
            if family=='wall':
                if d['status']!='blocked':continue
            elif d['coverage']!='missing_limit' or d['status']!='unknown':continue
            pid=d['part'];source=d['feature'];x=d['value']
            if family=='overhang' and not 0<x<90:continue
            field=next((m for m in parts[pid].get('manufacturing',[]) if m['id']==source),{})
            suggest(pid,family,x,source or d['id'],field.get('axis_deg'),
                    declared=field,**field.get('parameters',{}))
    for row in rows:
        code=row['code'];feature=row.get('feature') or {}
        if not isinstance(feature,dict):continue
        x=feature.get('value')
        if code=='printing.overhang_angle'and number(x) and 0<x<90:
            suggest(row['target'],'overhang',x,feature.get('location')or code)
        elif code.startswith('printing.wall')and number(x):
            suggest(row['target'],'wall',x,feature.get('location')or code)
    for link in case.get('assembly',{}).get('links',[]):
        if link.get('kind')!='snap':continue
        spec={**link,**case.get('closure',{}).get('connections',{}).get('specs',{}).get(link['id'],{})}
        for pid in ([spec['arm']] if isinstance(spec.get('arm'),str) else spec['parts']):
            suggest(pid,'snap_cycle',spec.get('cycles'),link['id'],**{k:v for k,v in spec.items()
                if k in FAMILIES['snap_cycle']['parameters'] and number(v)})
    for group in groups.values():
        group['parts'].sort()
        group['request']['levels'].sort()
        group['missing']=[k for k,v in group['request']['scope'].items() if v is None]+['acceptance']
        if group['request']['axis_deg']is None:group['missing'].append('axis_deg')
        if not group['request']['levels']:group['missing'].append('levels')
    work['requests'].extend(sorted(groups.values(),key=lambda g:(-len(g['parts']),g['family'],g['id'])))
    return work
