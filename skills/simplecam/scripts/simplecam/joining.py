"""Compare joining concepts using declared function, geometry and process evidence."""
from .common import STATES, digest, number, item, key_by_id, require
from .connections import snap, thread, span
from .join_specs import EPS, catalogue, lookup, positive, hardware, shaft_limits

ALIASES={'thread':'screw','seat':'connector','glue':'adhesive'}
ACTIONS={
    'snap':'复核卡臂同步压缩、槽底余量、材料层向、回弹与拆卸。',
    'guide':'核定位基准、防反装与最坏偏移下的导入行程。',
    'lock':'核对止退、旋转止挡、抗松与防脱证据。',
    'service':'核对全程装入、解锁、退出路径与操作空间。',
    'fit':'按配合带复核成品尺寸和量具误差，另验偏心及运动。',
    'boss':'按偏心后的最薄净壁调整柱座或移孔，复核根部和边距。',
    'thread':'校核通孔、螺距、有效啮合、工具和头下尺寸。',
    'insert':'核实型号、座孔、热影响与代表件的抗拔和抗扭。'}


def moving(case,ids):
    """Positive indication only. Equal action sets do not prove a rigid connection."""
    if len(ids)<2:return []
    changes=[]
    for f in case.get('fits',[]):
        if f.get('kind')in ('slide','rotate')and len(ids.intersection(f['parts']))>=2:
            changes.append('fit/'+f['id'])
    for m in case.get('codesign',{}).get('kinematics',{}).get('motions',[]):
        for j in m.get('joints',[]):
            if 0<len(ids.intersection(j.get('parts',[])))<len(ids):changes.append('joint/'+j['id'])
    for m in case.get('assembly',{}).get('motions',[]):
        way=m.get('waypoints_mm',{})
        if 0<len(ids.intersection(m.get('parts',way)))<len(ids) or len({digest(way.get(i))for i in ids})>1:
            changes.append('move/'+m['id'])
    return changes


def flex(r,check):
    """Opposing-arm displacement upper bound at the same signed slot section."""
    bad=[];need=[];a={}
    count=r.get('arm_count',2 if 'slot_mm'in r or 'arm_travel_mm'in r else None)
    if count is None:need.append('明确卡臂数及压缩截面')
    elif type(count)is not int or count not in (1,2):need.append('多臂变形需专门评估')
    if count==2:
        ds=r.get('arm_travel_mm',[r.get('deflection_mm')]*2)
        if len(ds)!=2 or None in ds or 'slot_mm' not in r:need.append('补相向位移、压缩截面和净槽宽')
        else:
            total=sum(positive(x)[1]for x in ds); available=positive(r['slot_mm'])[0]
            margin=span(r.get('slot_margin_mm',0))[1]
            a.update(closure_mm=total,minimum_slot_mm=round(total+margin,8),slot_residual_mm=round(available-total-margin,8))
            if available<total+margin-EPS:bad.append('压缩时槽宽不足')
            if 'slot_margin_mm'not in r:need.append('声明装配余量')
            if r.get('simultaneous')is False:
                bad.clear();need.append('异步动作需逐相位核对实际闭合量')
                a.pop('minimum_slot_mm')
            if 'deflection_mm'in r and max(positive(x)[1]for x in ds)>positive(r['deflection_mm'])[1]+EPS:
                need.append('应变输入未覆盖最大卡臂位移')
    try:
        x=snap(r)
        a['per_arm']=x
        if not x['within_model']:need.append('超出小挠度模型')
        if x['issues']:bad.append('卡臂应变或回弹余量不足')
        if 'recovered_overlap_mm'not in x:need.append('补回弹后有效咬合')
    except KeyError:need.append('补最不利卡臂尺寸与层向许用应变')
    if not r.get('evidence_id'):need.append('补实测或分析依据')
    check('snap','blocked' if bad else 'unknown' if need else 'pass','、'.join(bad+need)or '声明的卡臂尺寸与回弹预算相容。',**a)


def guide(r,check):
    bad=[];need=[];data={}
    if r.get('self_locating_required')or 'lead_in_mm'in r or 'misalignment_mm'in r:
        if r.get('self_locating')is False:bad.append('缺少自定位基准')
        elif r.get('self_locating')is not True:need.append('确认定位基准')
        if {'lead_in_mm','misalignment_mm'}<=r.keys():
            residual=span(r['lead_in_mm'])[0]-span(r['misalignment_mm'])[1]
            data['guide_residual_mm']=residual
            data['minimum_lead_mm']=span(r['misalignment_mm'])[1]
            if residual<-EPS:bad.append('导入横向捕捉量不足')
        else:need.append('补导入横向捕捉量与错位范围')
    if r.get('error_proof_required'):
        if r.get('reverse_possible')is True:bad.append('允许错误方向装入')
        elif r.get('reverse_possible')is not False:need.append('补反向装入对照')
    if bad or need or data or r.get('error_proof_required'):
        check('guide','blocked'if bad else 'unknown'if need else 'pass','、'.join(bad+need)or '导入与防错声明满足要求。',**data)


def evaluate(case,ctx,lib,op,spec,priority):
    members=op['parts']; key=op['id'];parts=ctx['parts']
    ids=[p for p in members if p not in (op.get('bolt'),op.get('nut'))]
    require(members and len(members)==len(set(members))and set(members)<=parts.keys(),'joining members')
    r={**op,**case.get('closure',{}).get('connections',{}).get('specs',{}).get(key,{}),**spec}
    method=ALIASES.get(op['kind'],op['kind'])
    methods=lib['methods']
    current=method if method in methods else None
    motion=moving(case,set(ids))
    # A single part retention note is not an assembly pair. Locate attached
    # interfaces instead of treating an unspecified second member as mergeable.
    related={}
    if len(ids)==1:
        for link in case.get('assembly',{}).get('links',[]):
            if ids[0] in link['parts'] and len(link['parts'])>=2:
                related['link/'+link['id']]=ALIASES.get(link['kind'],link['kind'])
        for fit in case.get('fits',[]):
            if ids[0] in fit['parts'] and fit['kind'] in ('thread','rotate','slide','clamp'):
                related['fit/'+fit['id']]='screw' if fit['kind']=='thread' else 'connector'
    relative=bool(motion)or r.get('relative_motion')is True
    stock=[p for p in ids if parts[p]['stock']]
    material={parts[i]['material']for i in ids if parts[i].get('material')}
    service=r.get('serviceable')
    require(all(type(r[k])is bool for k in ('relative_motion','serviceable','simultaneous','adhesive_allowed',
        'vibration','lock_required','self_locating_required','error_proof_required')if k in r),'joining condition must be boolean')
    facts=dict(r.get('facts',{}))
    exclusions=r.get('excluded',{})
    require(set(exclusions)<=methods.keys() and all(isinstance(x,str)and x.strip() for x in exclusions.values())
            and (not exclusions or r.get('owner')),'explicit owner and reasons required for exclusions')
    require(all(type(v)is bool for v in facts.values()),'expected Boolean joining facts')
    records=ctx.get('results',{}).get('connections',{}).get('links',{}).get(key,{})
    checks=[];rows=[];dimensions={};requests=[]
    def check(code,status,detail,**values):
        checks.append(dict(code='join.'+code,status=status,detail=detail,values=values))
        rows.append(item('fit'if code in ('fit','insert','boss')else 'insert'if code in ('service','guide')else 'retain',
            key,status,'join.'+code,detail,ACTIONS.get(code,methods.get(current,{}).get('next','补充连接方案。')),
            parts=members,issue_id=key+'/'+code,measurements=values))
        if status!='blocked':return
        h=r.get('hardware',{})
        rule={
            'snap':('slot_mm','minimum_slot_mm',r,r.get('slot_part')),
            'guide':('lead_in_mm','minimum_lead_mm',r,r.get('guide_part')),
            'boss':('boss_od_mm','min_boss_od_mm',h,h.get('part')),
            'insert':('depth_mm','min_depth_mm',h,h.get('part')),
            'thread':('clearance_hole_mm','clearance_mm',h,h.get('part'))
        }.get(code)
        if not rule:return
        field,bound,data,part=rule
        if field not in data or not number(values.get(bound))or span(data[field])[0]+EPS>=values[bound]:return
        if code=='snap' and 'slot_margin_mm'not in r:return
        mutable=[k for k in ids if not parts[k]['stock']]
        part=part or (mutable[0] if len(mutable)==1 else None)
        require(part is None or part in ids,'unrelated hardware geometry')
        requests.append(dict(id=key,rule='join.'+code,field=field,lower_mm=values[bound],upper_mm=None,
            current_mm=data[field],part=part if part in mutable else None,parts=members,mutable=mutable,
            reason=detail,constraints=['成品最小值，CAD 标称尺寸需另计公差。','保留库存件与功能面。',ACTIONS[code]],
            alternative='若无净余量，改用独立连接件并复核止退与装配行程。',mode='proposal',physical_release=False))
    def verify(name,value):
        if value is not None:
            require(type(value)is bool,'expected boolean for '+name)
            if facts.get(name)is not False:facts[name]=value
    for k in ('springback_verified','insertion_verified','retention_verified','release_access_verified'):
        verify(k,r.get(k))
    if current=='screw':
        bolt=op.get('bolt')
        tool=case.get('assembly',{}).get('tools',{}).get(bolt,{})
        if number(tool.get('diameter_mm')) and number(tool.get('access_mm')):
            verify('driver_access',positive(tool['diameter_mm'])[1]<tool['access_mm'])
        # A clear static diameter cannot override a collision or unverified sweep.
        states=[f['status']for f in ctx.get('findings',[]) if f.get('target')==bolt and f['code']=='tool.access']
        states.extend(p['status']for p in records.get('paths',[])if p.get('kind')=='driver')
        if 'blocked'in states:verify('driver_access',False)
        elif any(v!='pass'for v in states):
            if facts.get('driver_access')is True:del facts['driver_access']
        elif states:verify('driver_access',True)
        if 'geometry'in records:
            d=records['geometry']['diameter_mm']
            options=[k for k,a in lib['threads'].items()if abs(a['nominal_mm']-d)<1e-5]
            dimensions['thread_candidates']=options
        if 'length_mm'in r:
            try:
                chain=thread(r)
                dimensions['thread_chain']=chain
                verify('engagement_verified',not chain['issues'])
            except KeyError:pass
    if 'hardware'in r:
        dimensions.update(hardware(r['hardware'],lib,check))
    if current=='snap' or 'arm_count' in r or 'arm_travel_mm' in r:flex(r,check)
    guide(r,check)
    if current in ('snap','bayonet','connector','screw') and (
            r.get('lock_required')or current in ('snap','bayonet')or r.get('vibration')is True):
        value=facts.get('lock_verified')
        require(value is None or type(value)is bool,'lock_verified must be boolean')
        check('lock','unknown' if value is None else 'pass'if value else 'blocked','核对工作状态下的可靠止退。')
    if current in ('snap','connector','bayonet','screw') and (service or current=='screw' or 'entry_access'in facts):
        req=['entry_access']
        if service:req.append('release_access_verified')
        if current=='screw':req.append('driver_access')
        if current=='bayonet':req.append('twist_access')
        bad=[k for k in req if facts.get(k)is False];missing=[k for k in req if k not in facts]
        check('service','blocked'if bad else 'unknown'if missing else 'pass','复核装入、工具和拆卸通路。',denied=bad,missing=missing)
    choices={}
    for name,policy in methods.items():
        issues=[];missing=[];needs=list(policy['requires'])
        if name in exclusions:issues.append(exclusions[name])
        if name==current and records.get('status')=='blocked':issues.append('连接计算或工具检查存在冲突')
        if name==current and records.get('status')=='unknown' and name in ('screw','snap'):missing.append('connection_evidence')
        if len(ids)<2:missing.append('mating_part')
        if name in ('integral','adhesive'):
            if relative:issues.append('保留相对运动')
            elif r.get('relative_motion')is not False:missing.append('relative_motion')
            if service is True:issues.append('需要分离维护')
            elif service is not False:missing.append('serviceable')
        elif relative:needs.append('preserves_motion')
        if name=='integral':
            if stock:issues.append('库存件不可合并')
            if len(material)>1:issues.append('保留不同材料')
            if not all(parts[p].get('material')for p in ids):missing.append('material')
            dims=r.get('combined_bounds_mm')
            limit=ctx.get('profile',{}).get('usable_mm')
            if dims is None or not limit:missing.append('merged_envelope')
            else:
                require(len(dims)==3 and all(number(x)and x>0 for x in dims),'combined bounds')
                if any(a>b+EPS for a,b in zip(dims,limit)):issues.append('合体后指定姿态超出成型范围')
        elif name=='adhesive':
            if stock:needs.append('stock_bond_permitted')
            if r.get('adhesive_allowed')is False:issues.append('禁止胶接')
            for k in ('surface','exception','bond_process','owner','bond_test_id'):
                if not isinstance(r.get(k),str)or not r[k].strip():missing.append(k)
            needs.append('no_squeeze_interference')
        else:
            if stock:needs.append('stock_preserved')
            if service:needs.append('release_access_verified')
        if name in ('snap','bayonet') or ((r.get('lock_required') or r.get('vibration'))and name in priority and name!='integral'):
            needs.append('lock_verified')
        if name=='snap' and not any(t['code']=='join.snap'for t in checks):missing.append('arm_geometry')
        for k in dict.fromkeys(needs):
            v=facts.get(k)
            require(v is None or type(v)is bool,'invalid joining fact '+k)
            if v is False:issues.append(k)
            elif v is None:missing.append(k)
        for t in checks:
            kind=t['code'].split('.')[-1]
            applies={'snap':'snap','thread':'screw','insert':'screw','boss':'screw'}.get(kind,current)
            if name!=applies and kind not in ('guide','fit'):continue
            if t['status']=='blocked':issues.append(t['code'])
            if t['status']=='unknown':missing.append(t['code'])
        choices[name]=dict(title=policy['title'],status='excluded' if issues else 'unresolved'if missing else 'candidate',
            excluded=issues,needs=missing,next=policy['next'])
    viable=[k for k in priority if choices[k]['status']=='candidate']
    provisional=[k for k in priority if choices[k]['status']=='unresolved']
    glue=choices['adhesive']
    if viable or provisional:
        glue['status']='excluded' if viable else ('excluded' if glue['excluded']else 'unresolved')
        if viable:glue['excluded'].append('有可用的非胶方案')
        else:glue['needs'].append('mechanical_review')
    recommendation=next(iter(viable),None)
    if not recommendation and glue['status']=='candidate':recommendation='adhesive'
    candidates=[k for k in provisional if k in related.values()]if len(ids)<2 else provisional
    if relative and 'connector'in candidates:candidates=['connector']+candidates
    investigate=None if recommendation else (current if current in provisional else next(iter(candidates),None))
    if current=='adhesive' or recommendation=='adhesive':
        state='blocked' if glue['excluded'] else 'warning' if recommendation=='adhesive'else 'unknown'
        check('bond',state,'胶接须逐项排除非胶方案，保留工艺、表面、试验与人工审核。')
    if current=='integral':
        check('integration',dict(candidate='pass',excluded='blocked',unresolved='unknown')[choices[current]['status']],
              '复核一体成型与制造、运动、维护约束。')
    status='unknown'
    if current and choices[current]['status']=='excluded':status='blocked'
    elif current and current==recommendation:status='warning' if current=='adhesive' else 'pass'
    elif recommendation:status='warning'
    selected=recommendation or investigate
    order=list(dict.fromkeys(viable+([selected] if selected else [])+candidates))
    disposition='candidate' if recommendation else 'conditional' if selected else 'map_members' if len(ids)<2 else 'redesign'
    if recommendation:detail='按声明条件优先复核'+methods[recommendation]['title']+'。'
    elif len(ids)<2:
        detail='先定位实际配合件。'
        if selected:detail+='依据相邻连接优先核查'+methods[selected]['title']+'。'
    elif investigate:
        detail=('保留原'+methods[current]['title']+'方案，补充验证。' if investigate==current else
                '优先尝试'+methods[investigate]['title']+'，需补充验证。')
    else:detail='没有经证实可行的连接，需重选结构。'
    if relative:detail+='需保留相对运动。'
    if stock:detail+='库存件维持原接口。'
    check('select',status,detail,related=related)
    if investigate or recommendation:
        rows[-1]['action']=methods[recommendation or investigate]['next']
    selection=dict(method=selected,disposition=disposition,priority=order,reason=detail,
                   pending=choices[selected]['needs'] if selected else ['mating_part'] if len(ids)<2 else [])
    result=dict(id=key,selection=selection,parts=members,subjects=ids,declared=current,stock=stock,motion_evidence=motion,
                relative_motion=True if relative else r.get('relative_motion'),alternatives=choices,
                recommendation=recommendation,investigate=investigate,related=related,hardware=dimensions,checks=checks,
                status=max((q['status'] for q in rows),key=STATES.index),physical_release=False)
    return result,rows,requests


def handling(sequence,links,findings):
    # Count transitions in the proposed order. Never infer a driver type from a tool diameter.
    operations=key_by_id(sequence['steps'])
    require(operations and set(sequence)<={'steps','max_tool_changes','max_turns'},'handling sequence')
    cost={}
    for field,key,code in (('tool','tool_changes','换工具'),('fixture_pose','turns','翻转工件')):
        values=[]
        for op in operations.values():
            require(op['link'] in links and set(op)<={'id','link','tool','fixture_pose'},'unknown handling step')
            v=op.get(field)
            require(v is None or isinstance(v,str)and v.strip(),'handling identity')
            if v is not None:values.append(v)
        changes=sum(a!=b for a,b in zip(values,values[1:]))
        full=len(values)==len(operations)
        limit=sequence.get('max_'+key)
        require(limit is None or type(limit)is int and limit>=0,'nonnegative handling target')
        excess=limit is not None and changes>limit
        status='warning' if excess else 'unknown'if not full else 'pass'
        cost[key]=dict(minimum=changes,complete=full,limit=limit,status=status)
        findings.append(item('insert','@handling',status,'join.'+key,code+'至少 '+str(changes)+' 次。',
                      '只比较相同装配任务。合并操作前重验先后约束、工具路径和可达性。'))
    return dict(steps=len(operations),**cost)

def analyze(case,ctx):
    config=case.get('joining',{})
    lib=catalogue(config.get('catalogue'))
    priority=config.get('priority',lib['priority'])
    require(type(priority)is list and sorted(priority)==sorted(lib['priority']),'rank all non-bond options')
    interfaces=config.get('interfaces',{})
    links=dict(key_by_id(case.get('assembly',{}).get('links',[])))
    for key,r in interfaces.items():
        if key not in links:
            links[key]=dict(r,id=key,kind=r.get('kind','other'))
        else:
            require(all(r[k]==links[key].get(k) for k in ('parts','kind','bolt','nut')if k in r),'cannot change declared joint')
    decisions=[];findings=[];requests=[]
    for key,op in links.items():
        d,rows,tasks=evaluate(case,ctx,lib,op,interfaces.get(key,{}),priority)
        requests.extend(tasks)
        decisions.append(d);findings.extend(rows)
    references=[]
    for f in case.get('fits',[]):
        if f.get('model')!='pair' or f['kind']!='thread' or not f.get('values_mm'):continue
        hole,shaft=f['values_mm']
        options=[name for name,t in lib['threads'].items()if abs(t['nominal_mm']-shaft)<EPS]
        references.append(dict(fit=f['id'],parts=f['parts'],hole_mm=hole,shaft_mm=shaft,
            nominal_candidates=[lookup(lib,t)for t in options],status='reference_only'))
    effort=handling(config['handling'],links,findings) if 'handling'in config else None
    return dict(**({'handling':effort} if effort else {}),schema='simplecam.joining/1',status=max((r['status']for r in findings),key=STATES.index,default='unknown'),
                decisions=decisions,findings=findings,thread_references=references,requests=requests,
                catalogue_sha256=digest(lib),physical_release=False)
