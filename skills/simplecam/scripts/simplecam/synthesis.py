"""Optional paired-feature and handling estimates. No geometry change or physical approval."""
from math import ceil, radians, tan
from .common import require, number, item, key_by_id
from .fits import interval
from .joining import flex
from .connections import span

COSTS=('operations','tool_changes','flips','holds','service_operations')
EPS=1e-8


def dimensions(record,keys,zero=()):
    require(isinstance(record,dict) and all(number(record.get(k)) and
            (record[k]>=0 if k in zero else record[k]>0) for k in keys),'invalid synthesis dimensions')


def fit_window(rule,pair,parts,dev):
    """Order is receiving width followed by inserted width. Budget is full width."""
    require(set(rule)<={'outer_mm','inner_mm','inner_range_mm','min_mm','max_mm'},'fit fields')
    dimensions(rule,['outer_mm'])
    require(all(number(rule.get(k)) for k in ('min_mm','max_mm')) and
            rule['min_mm']<=rule['max_mm'],'define both clearance limits')
    require(('inner_range_mm'in rule)!=('inner_mm'in rule),'fixed receiving size or design range')
    require(not parts[pair[0]]['stock'] or 'inner_mm'in rule,'stock receiving feature is immutable')
    lo,hi=span(rule.get('inner_range_mm',rule.get('inner_mm')))
    require(lo>0,'positive receiving size')
    t=rule['outer_mm']
    def bounds(n):
        return interval(dict(model='pair',parts=pair,values_mm=[n,t],min_mm=rule['min_mm'],
                             max_mm=rule['max_mm']),parts,dev,{})
    b=bounds(lo)
    lower=max(b['first_min_mm'],lo)
    upper=min(b['first_max_mm'],hi)
    out=dict(outer_mm=t,allowed_mm=[rule['min_mm'],rule['max_mm']],owner_window_mm=[lo,hi],
             budget_window_mm=[b['first_min_mm'],b['first_max_mm']])
    if lower>upper+EPS:
        return dict(out,conflict='fit_window',feasible_mm=None)
    chosen=(lower+upper)/2
    return dict(out,inner_mm=chosen,feasible_mm=[lower,upper],budget=bounds(chosen))


def guide(stop,fit,dev):
    """Transverse removable shoulder. Overlap is a one-sided linear chain."""
    require(set(stop)<={'overlap_mm','release_mm','lead_in_mm'},'stop fields')
    dimensions(stop,['overlap_mm','release_mm'])
    allowance=sum(dev[t] for t in fit['budget']['terms'])+dev['offset']
    low=stop['overlap_mm']-allowance
    stroke=stop['overlap_mm']+allowance
    capture=max(0,-fit['budget']['low']/2)+dev['offset']
    lead=stop.get('lead_in_mm',capture)
    require(number(lead) and lead>=0,'lead-in capture')
    out=dict(receiver=dict(width_mm=fit['inner_mm'],lead_in_mm=lead),
             insert=dict(width_mm=fit['outer_mm'],shoulder_mm=stop['overlap_mm']),
             minimum_overlap_mm=round(low,8),minimum_release_mm=round(stroke,8),
             release_mm=stop['release_mm'],steps=['guide','seat','engage_stop'],
             remove=['withdraw_stop','reverse_entry'])
    if fit['budget']['low']<0 or lead<capture-EPS:out['conflict']='guide_capture'
    elif low<=EPS or stop['release_mm']<stroke-EPS:out['conflict']='stop_release'
    return out


def paired_snap(q,dev):
    """Opposing identical arms. Width dimensions are measured across the pair."""
    fields={'stem_mm','throat_mm','hook_mm','beam_mm','slot_mm','slot_margin_mm',
            'allowable_strain','set_mm','min_engagement_mm','release_mm'}
    require(set(q)<=fields|{'strain_factor'},'snap fields')
    dimensions(q,fields,{'set_mm','slot_margin_mm'})
    t,e=dev['printed'],dev['offset']
    stem,slot,opening=q['stem_mm'],q['slot_mm'],q['throat_mm']
    hook_width=stem+2*q['hook_mm']
    overlap=(hook_width-opening)/2
    # Tolerance applies to the measured outside-to-outside widths, once per side.
    movement=overlap+t+e
    engagement=overlap-t-e
    thickness=(stem-slot)/2
    receiver=dict(throat_mm=opening,pocket_min_mm=round(hook_width+2*(t+e),8))
    insert=dict(width_mm=stem,tip_width_mm=hook_width,arm_mm=thickness,slot_mm=slot,beam_mm=q['beam_mm'])
    out=dict(receiver=receiver,insert=insert,travel_per_arm_mm=round(movement,8),
             minimum_overlap_mm=round(engagement-q['set_mm'],8),release_mm=q['release_mm'],
             steps=['align','compress_both','recover'],remove=['release_both','reverse_entry'])
    if thickness<=t or slot<=t or q['beam_mm']<=t:return dict(out,conflict='snap_section')
    if opening-stem<2*(t+e)-EPS:return dict(out,conflict='snap_guide')
    if engagement<=0:return dict(out,conflict='snap_engagement')
    if q['release_mm']<movement-EPS:return dict(out,conflict='snap_release')
    params=dict(arm_count=2,beam_mm=q['beam_mm']-t,thickness_mm=thickness+t,
        deflection_mm=movement,slot_mm=slot-t,slot_margin_mm=q['slot_margin_mm'],
        engagement_mm=engagement,min_engagement_mm=q['min_engagement_mm'],set_mm=q['set_mm'],
        allowable_strain=q['allowable_strain'],strain_factor=q.get('strain_factor',1))
    def result(code,status,note,**metrics):
        out.update(screen=metrics,estimate_status=status)
        if status=='blocked':out.update(conflict='snap_limits')
        if not metrics['per_arm']['within_model']:out['outside_model']=True
    flex(params,result)
    return out


def relief(loc,q,features,cfg):
    require(loc in features,'unknown roof')
    f=features[loc]
    require(f['kind']=='roof' and f.get('relief') and f.get('functional') is False and
            f.get('loaded') is False,'protected roof')
    require(set(q)=={'span_mm','angle_deg','available_mm'},'roof fields')
    dimensions(q,q)
    require(q['angle_deg']<90,'slope measured from horizontal')
    layer=cfg['layer_mm']
    layers=ceil((q['span_mm']/2)*tan(radians(q['angle_deg']))/layer-EPS)
    height=round(max(1,layers)*layer,8)
    out=dict(pattern='symmetric_roof',direction=f['down'],span_mm=q['span_mm'],rise_mm=height,
             available_mm=q['available_mm'],minimum_slope_deg=q['angle_deg'],
             section_mm=[[0,0],[q['span_mm']/2,height],[q['span_mm'],0]],
             verify=['protected_faces','remaining_wall','overhang_coupon','slice'])
    if height>q['available_mm']+EPS:out.update(conflict='relief_space')
    return out

def prepare(config,f,joints,cfg,defaults):
    require(isinstance(config,dict) and set(config)<={'interfaces','roofs'},'unknown synthesis option')
    parts={k:dict(stock='stock_sha256'in x) for k,x in f.items()}
    dev=cfg.get('tolerances',{})
    features={k+'/'+x['id']:x for k,p in f.items()for x in p.get('features',[])}
    roofs={k:relief(k,q,features,cfg)for k,q in config.get('roofs',{}).items()}
    links={}
    for k,specs in config.get('interfaces',{}).items():
        require(k in joints and isinstance(specs,dict),'unknown synthesis interface')
        j=joints[k];pair=j['pair']
        terms={'offset'}|{'stock' if parts[t]['stock']else 'printed' for t in pair}
        for m,q in specs.items():
            require(m in j.get('methods',defaults) and m!='integral' and isinstance(q,dict),'invalid synthesis method')
            require(set(q)<={'quantity','tools','hold','flip','fit','fit_ids','stop','snap'},'unknown method option')
            count=q.get('quantity',1)
            require(type(count)is int and count>0 and all(type(q.get(i,False))is bool for i in ('hold','flip')),
                    'invalid handling quantities')
            require('stop'not in q or (m=='connector' and 'fit'in q),'stop requires a connector fit')
            require('snap'not in q or (m=='snap' and 'fit'not in q),'snap uses its own paired dimensions')
            require(not ('snap'in q or 'stop'in q) or all(not parts[t]['stock'] for t in pair),
                    'paired feature would modify stock')
            tools=q.get('tools',[j.get('tool','driver')] if m=='screw' else [])
            require(isinstance(tools,list) and all(isinstance(t,str) and t.strip() for t in tools)
                    and len(set(tools))==len(tools) and (m!='screw' or tools),'invalid tool set')
            data=links[k,m]=dict(quantity=count,tools=tools,hold=q.get('hold',False),flip=q.get('flip',False))
            if 'fit_ids' in q:
                ids=q['fit_ids']
                require('fit' in q and isinstance(ids,list) and len(ids)==count and
                        all(isinstance(k,str) and k.strip() for k in ids) and len(set(ids))==count,
                        'one unique fit id per declared location')
                data.update(fit_ids=ids)
            if not terms<=dev.keys() and ('fit'in q or 'snap'in q):
                data['missing_tolerance']=sorted(terms-dev.keys())
                continue
            if 'fit'in q:
                data['fit']=dim=fit_window(q['fit'],pair,parts,dev)
                if dim.get('conflict'):
                    data.update(conflict=dim['conflict']);continue
                if 'stop'in q:
                    data['guide']=guide(q['stop'],dim,dev)
                    if 'conflict'in data['guide']:data.update(conflict=data['guide']['conflict'])
            if 'snap'in q:
                data['snap']=paired_snap(q['snap'],dev)
                if 'conflict'in data['snap']:data.update(conflict=data['snap']['conflict'])
    return dict(interfaces=links,roofs=roofs)


def attach(compiled,row,joints,cost,needs):
    """One insertion per group and one engagement per location. Tools on a joint act together."""
    operations=[];links={};tools=set();previous=set()
    metrics=dict.fromkeys(COSTS,0)
    service_steps=[]
    for index,s in enumerate(row['steps']):
        metrics['operations']+=1
        operations.append(dict(kind='place',members=s['members'],entry=s['entry']))
        for k in s['engage']:
            m=row['methods'][k];j=joints[k]
            fallback=dict(quantity=1,tools=[j.get('tool','driver')] if m=='screw'else [],hold=False,flip=False)
            detail=compiled['interfaces'].get((k,m),fallback)
            n=detail['quantity'];kit=set(detail['tools'])
            metrics['operations']+=n
            metrics['holds']+=n*int(detail['hold'])
            # One fixture reorientation per batch. Entry axis changes alone do not imply a flip.
            metrics['flips']+=int(detail['flip'])
            if kit:
                metrics['tool_changes']+=int(bool(previous) and kit!=previous)
                previous=kit;tools.update(kit)
            if j['service']:service_steps.append(index)
            checks=['seat','access','release','first_article']
            if detail.get('missing_tolerance'):needs.append(k+'/tolerances')
            if 'fit'in detail:checks.append('fit_section')
            if n>1:checks.append('pattern_pitch');needs.append(k+'/pattern_pitch')
            if 'snap'in detail:
                checks.extend(['layer_axis','strain','recovery','cycles'])
                needs.append(k+'/material_test')
                if detail['snap'].get('outside_model'):needs.append(k+'/nonlinear_check')
            if 'guide'in detail:checks.append('stop_capture')
            travel=[s['offset_mm'],[0,0,0]]
            links[k]=dict(detail,method=m,pair=j['pair'],moving=next(x for x in j['pair']if x in s['members']),
                          entry=s['entry'],insert_mm=travel,withdraw_mm=travel[::-1],verify=checks)
            operations.append(dict(kind='engage',at=k,method=m,quantity=n,tools=detail['tools'],
                                   hold=detail['hold'],flip=detail['flip']))
    # One-at-a-time service proxy: reverse the declared build to each requested stage, including obstructions.
    if service_steps:
        counts={i:1+sum(links[k]['quantity']for k in s['engage'])for i,s in enumerate(row['steps'])}
        metrics['service_operations']=sum(sum(counts[i]for i in range(at,len(counts)))for at in set(service_steps))
    cost.update(metrics,tools=len(tools))
    active={a['at']:compiled['roofs'][a['at']]for a in row['actions']
            if a['pattern']=='relief' and a['at']in compiled['roofs']}
    return dict(interfaces=links,operations=operations,roofs=active,physical_release=False)


def validate_order(case,row):
    """Keep each declared design site and both endpoints. The live fit check owns error budgets."""
    errors=[];seen=set()
    links=row.get('synthesis',{}).get('interfaces',{})
    if not any('fit_ids' in v for v in links.values()):return errors
    bindings=case['dfam']['bindings']
    try:
        fits=key_by_id(case.get('fits',[]))
    except (KeyError,TypeError,ValueError):
        return [item('fit','@concept','blocked','dfam.fit_binding','配合表缺少唯一编号。','恢复工单中各安装位的配合编号。')]
    for v in row.get('domain',{}).get('variables',[]):
        if not v.get('fit_ids'):continue
        part=bindings[v['function']];name=v['name']
        try:
            actual={fid:op for fid,op in fits.items() if op.get('parameter',{}).get('part')==part
                    and op['parameter'].get('name')==name}
            require(set(actual)==set(v['fit_ids']),'参数使用点与所选方案不一致。')
            values=[]
            for op in actual.values():
                p=op['parameter']
                require(p.get('index')==0 and p.get('limits_mm')==v['limits_mm'],
                        '参数责任端或修改授权发生变化。')
                values.append(op['values_mm'][0])
            require(all(number(x) and x==values[0] and v['limits_mm'][0]<=x<=v['limits_mm'][1]
                        for x in values),'共用变量各处尺寸不一致或越过授权边界。')
            if 'uses' in v:
                from .coordination import graph
                links_by_id={r['fit']:r for r in graph(case)}
                require(all(all(links_by_id[u['fit']][k]==u[k] for k in ('surface','datum','feature'))
                            for u in v['uses']),'特征、工作面或基准与概念绑定不符。')
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            errors.append(item('fit',name,'blocked','dfam.variable_binding',str(exc),
                        '由参数所有者核对全部使用点和授权范围。',parts=[part],interfaces=v['fit_ids']))
    for jid,data in links.items():
        if 'fit_ids' not in data:continue
        pair=[bindings[name]for name in data['pair']]
        for fid in data['fit_ids']:
            try:
                require(fid not in seen,'一个配合编号不能代替多个独立位置。')
                seen.add(fid)
                op=fits.get(fid,{})
                require(op.get('model')=='pair' and op.get('parts')==pair,'缺少配合或接收端、插入端不符。')
                dim=data.get('fit')
                require(dim,'缺少公差输入，须先重新计算该接头的允许尺寸。')
                values=op.get('values_mm')
                require(isinstance(values,(tuple,list)) and len(values)==2 and all(map(number,values)),
                        '配合尺寸不完整。')
                if 'features' in op:
                    fs=op['features']
                    require(isinstance(fs,list) and len(fs)==2 and all(
                        isinstance(f,dict) and f.get('part')==pair[i] and f.get('hole') is (i==0)
                        and number(f.get('mm')) and abs(f['mm']-values[i])<=EPS for i,f in enumerate(fs)),
                        '配合截面缺端点、顺序或尺寸不符。')
                low,high=dim['owner_window_mm']
                require(low-EPS<=values[0]<=high+EPS and abs(values[1]-dim['outer_mm'])<=EPS,
                        '接收端尺寸超出授权范围，或插入端尺寸已改变。')
                require(all(number(op.get(k)) and abs(op[k]-v)<=EPS
                            for k,v in zip(('min_mm','max_mm'),dim['allowed_mm'])),'功能上下限漂移。')
            except ValueError as exc:
                errors.append(item('fit',fid,'blocked','dfam.fit_binding',str(exc),
                                   '恢复选定接口的原始工单，或返回构型阶段重新确认。',parts=pair,interface=jid))
    return errors
