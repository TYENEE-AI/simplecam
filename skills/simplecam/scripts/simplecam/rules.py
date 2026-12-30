"""Single rule pass shared by concept planning, owner preflight and post-CAD review."""
from collections import Counter
from .common import digest,key_by_id,number,require,item,save,STATES
from .rulebase import ASSETS,read,catalog,select,applies,meets
from .rulefacts import collect

def scoped_limits(case,part,spec):
    """Intersect only commensurate constraints. Advisory limits cannot overwrite a hard requirement."""
    cfg=case.get('closure',{})
    key=spec.get('limit_key')
    if not key:return []
    local=cfg.get('localcheck',{})
    result=[]
    if part in local.get('parts',[]) and number(local.get(key)):
        result.append(('localcheck',local[key],'warning'))
    pose=cfg.get('orientation',{}).get('parts',{})
    pose=pose.get(part,{})if isinstance(pose,dict)else {}
    if number(pose.get(key)):result.append(('orientation',pose[key],'blocked'))
    return result

def evaluate(case,ctx,stage,findings):
    book=catalog();specs=key_by_id(book['metrics']);policy=select(case,ctx['root'])
    profile=ctx['profile'];inputs=ctx['parts']
    facts,external,links,new=collect(case,ctx,specs) if profile.get('process')=='fdm' else ([],{},{},[])
    results=[];requests=[]
    def report(k,key,code,status,detail,action,**more):
        new.append(item('make',k,status,code,detail,action,parts=[k],issue_id=key,**more))
    conflicts={(r['target'],r['issue_id'])for r in new if r['code']=='rule.declaration_conflict'}
    if profile.get('process')=='fdm':
        for pid,p in inputs.items():
            if p['stock']:continue
            fields={d['id']:d for d in p.get('manufacturing',[])}
            available=[f for f in facts if f['context']['part']==pid]
            for metric,spec in specs.items():
                group=[f for f in available if f['metric']==metric]
                scales=[]
                if spec.get('scale') and number(profile.get(spec['scale'])):
                    scales=[('screen',round(profile[spec['scale']]*spec['factor'],6),spec['severity'])]
                limits=scales+scoped_limits(case,pid,spec)
                for f in group:
                    feature=f['context']['feature']
                    field=fields.get(feature) if f['method']=='declaration' else None
                    if field and f['value'] is None:
                        proof=dict(id=metric,part=pid,feature=feature,method='declaration',value=None,
                                   unit=spec['unit'],coverage='missing',status='unknown')
                        results.append(proof)
                        report(pid,metric+'@'+feature,'rule.missing_value','unknown',
                            f"{feature} 的{spec['title']}尚未声明。",'补充当前方案的特征值和方向，再比较制造条件。',
                            proof=proof,owner=spec['owner'])
                        continue
                    if not limits:
                        # A design constraint for a different feature, material or unknown
                        # direction cannot substitute for this feature's operating limit.
                        if field and any(r['metric']==metric and applies(r,f['context'])is True
                                         for r in policy['rules']):continue
                        proof=dict(id=metric,part=pid,coverage='missing_limit',method=f['method'],status=None)
                        if field and (pid,feature) not in conflicts and (spec['source']=='test' or metric=='in_place_mm'
                                                                       or field.get('critical') or 'parameter' in field):
                            proof.update(feature=feature,value=f['value'],unit=f['unit'],op=spec['op'],
                                         direction=f['context']['direction'],status='unknown')
                            report(pid,metric+'@'+feature,'rule.missing_limit','unknown',
                                f"{feature} 的{spec['title']} {f['value']:g} {spec['unit']} 缺少适用判据。",
                                f"{feature} 补同工况判据或改构型。"+spec['action'],proof=proof,owner=spec['owner'])
                        results.append(proof)
                        continue
                    for source,limit,severity in limits:
                        measured=f['value']
                        passed=number(measured)and meets(spec['op'],measured,limit)
                        if scales and f['method']=='declaration' and number(measured):
                            passed=measured>=limit-1e-8  # Same tolerance as capability.constraints
                        status=severity if number(measured)and not passed else 'pass'if passed and f['coverage']=='measured'else 'unknown'
                        detail=dict(id=metric,part=pid,feature=f['context']['feature'],source=source,op=spec['op'],
                            method=f['method'],value=measured,unit=f['unit'],limit=limit,status=status,coverage=f['coverage'])
                        results.append(detail)
                        if scales and f['method']=='declaration' and f['context']['feature'] and status=='blocked':
                            if field.get('whole_part') and p.get(metric)==measured and any(
                                    r['target']==pid and r['code']=='design.'+metric and r.get('issue_id')==metric
                                    for r in findings):continue
                            report(pid,metric+'@'+f['context']['feature'],'design.'+metric,status,f"{spec['title']}小于项目下限 {limit:g} mm。",
                                   spec['action'],proof=detail,owner=spec['owner'])
                        if scales and f['method']=='STEP':
                            code='design.'+metric
                            report(pid,metric,code,status,f"定向 STEP {spec['title']}筛查 {measured:g} mm，项目保守下限 {limit:g} mm。",
                                   spec['action'],proof=detail,owner=spec['owner'])
                            # An explicit whole-part minimum may bind to the conservative STEP extremum.
                            for field in fields.values():
                                if field['metric']==metric and field.get('whole_part')is True:
                                    report(pid,metric+'@'+field['id'],code,status,'重新核对整个零件的最小截面。',
                                        spec['action'],proof=dict(detail,feature=field['id']),owner=spec['owner'])
                        elif not scales and status!='pass':
                            report(pid,metric,'rule.'+metric,status,f"{spec['title']}需核对 {limit:g} {f['unit']}。",
                                    spec['action'],proof=detail,owner=spec['owner'])
            for r in policy['rules']:
                spec=specs[r['metric']];key=r['id']
                candidates=[f for f in available if f['metric']==r['metric']]
                # Preserve the part context even when a requested feature is absent.
                base={a:profile.get(a)for a in ('model','process','layer_mm','nozzle_mm','device_id','plate','preset_sha256')}
                base.update({a:p.get(a)for a in ('role','material','lot','conditioning','assembly_mode','duty','support')})
                base['part']=pid
                if available:base.update(available[0]['context']);base.pop('feature',None);base.pop('direction',None)
                if applies(r,base)is False:continue
                matched=[f for f in candidates if applies(r,f['context'])is True]
                # A whole-part extremum may corroborate only the same, explicitly designated full-part minimum.
                if r['scope'].get('feature') and any(d.get('whole_part') is True and d['metric']==r['metric']
                    and d['id']==r['scope']['feature']for d in p.get('manufacturing',[])):
                    for f in candidates:
                        if f['method']=='STEP' and applies(r,dict(f['context'],feature=r['scope']['feature'])) is True:
                            matched.append(f)
                measured=[f for f in matched if number(f['value'])]
                pick=min if spec['op']=='min'else max
                witness=pick(sorted(measured,key=lambda f:f['method']in ('trial','declaration')),
                             key=lambda f:f['value'])if measured else {}
                value=witness.get('value')
                supported=bool(witness and witness['coverage']=='measured' and
                               (stage=='plan' or witness['method']!='declaration') and
                               not any(f['coverage']in ('incomplete','missing')for f in matched))
                coverage=('missing' if not witness else 'incomplete' if not supported else 'measured')
                status=(r['severity'] if value is not None and not meets(spec['op'],value,r['limit'])
                        else 'pass' if supported else 'unknown')
                detail=dict(id=key,metric=spec['id'],part=pid,feature=r['scope'].get('feature'),op=spec['op'],
                    method=witness.get('method'),value=value,unit=spec['unit'],limit=r['limit'],coverage=coverage,
                    status=status,source=r['source'],version=r['version'],criteria=digest(r))
                results.append(detail)
                report(pid,key,'rule.requirement',status,f"{key} · {spec['title']} {value if value is not None else '待测'} {spec['unit']}，"
                        f"约束 {spec['op']} {r['limit']}。",r['action'],proof=detail,owner=spec['owner'])
        selection=policy.get('process_selection',{})
        for check in selection.get('checks',[]):
            key=check.get('bound_id')
            if check['missing'] and check['status']=='unknown':
                report('@process',check['context']+'/'+check['rule'],'rule.context','unknown',
                       '缺少范围 '+','.join(check['missing']),'补齐适用范围后重选。',proof=check)
            if key and not any(t['id']==key for t in results):
                report('@process',key,'rule.context','unknown','工单范围与所选规则不一致。',
                       '核对功能面、材料、方向和工艺后重选规则。',proof=check)
        for k in selection.get('pending',[]):
            if k.startswith('rule/'):
                report('@process',k,'rule.context','unknown','必选规则未命中。','补齐适用范围后重新选择。')
        for rule in policy['rules']:
            target=rule['scope'].get('part')
            if target:require(target in inputs and not inputs[target]['stock'],'rule target must be a custom part')
    for pid,sections in case.get('rulebook',{}).get('sections',{}).items():
        require(pid in inputs and not inputs[pid]['stock'],'critical section target')
        for key in key_by_id(sections):
            if not any(f['code']=='dfm.local.section' and f['target']==pid and f.get('issue_id')==key for f in findings):
                report(pid,key,'rule.section','unknown','关键截面尚未测量。','把该零件加入定向 STEP 局部复查。')
    findings.extend(new)
    # A feature request must not be satisfied by a part-wide pass on an unrelated check.
    for req in key_by_id(policy['required']).values():
        target=req['part'];code=req['check']
        require(set(req)<={'id','part','check','condition','feature'} and
            target in inputs and isinstance(code,str)and code and
            ('condition' not in req or code.startswith('cae.')),'required check identity')
        related=[f for f in findings if f['code']==code and (f['target']==target or target in f.get('parts',[]))
                 and ('feature'not in req or req['feature']==f.get('issue_id'))]
        measured=[f for f in related if f['status']in ('pass','blocked','warning')]
        if code.startswith('cae.'):
            # A solved stiffness condition is scoped to the declared load case and part.
            measured=[f for f in related if f['status'] in ('pass','blocked') and
                      req.get('condition')==f['target'] and req.get('condition')]
        if code.startswith('printing.'):
            measured=[o for o in external.get(target,{}).get('outcomes',[])if o['rule']==code and
                      o['coverage']=='measured' and 'feature'not in req]
        if not measured:
            findings.append(item('make',target,'unknown','rule.required','专项证据缺失 '+code,
                '重新测量指定特征并核对适用阈值。',parts=[target],issue_id=req['id']))
    # One pre-CAD interval per declared scalar. Proposals do not modify input or CAD.
    fit_names={(v.get('part'),v.get('name')) for op in case.get('fits',[]) if (v:=op.get('parameter'))}
    for pid,p in (inputs.items()if profile.get('process')=='fdm'else []):
        if p['stock'] or any(pid==k for k,_ in conflicts):continue
        fields=p.get('manufacturing',[])
        if len({m['id']for m in fields})!=len(fields):
            if any('parameter' in m for m in fields):
                findings.append(item('make',pid,'unknown','rule.owner_alias','CAD 可调特征存在重复记录。',
                                     '保留唯一的特征声明后重新求解。',parts=[pid]))
            continue
        names=Counter(m['parameter']['name'] for m in p.get('manufacturing',[])if 'parameter' in m)
        for m in p.get('manufacturing',[]):
            if 'parameter'not in m or m.get('value') is None:continue
            spec=specs[m['metric']];v=m['value'];var=m['parameter'];lo,hi=var['limits_mm']
            require(spec['unit']=='mm' and isinstance(var['name'],str)and var['name'].strip() and
                    all(map(number,(lo,v,hi)))and lo<=v<=hi,'owner length parameter range')
            if names[var['name']]>1 or (pid,var['name']) in fit_names:
                findings.append(item('make',pid,'blocked','rule.shared_parameter','驱动同一参数的尺寸尚未合并约束。',
                                     '由 CAD 端合并尺寸与授权范围后重新提交。',parts=[pid],issue_id=m['id']))
                continue
            f=next(t for t in facts if t['context']['part']==pid and t['context']['feature']==m['id'] and t['method']=='declaration')
            if any(r['metric']==spec['id'] and r['severity']=='blocked' and
                   applies(r,f['context'])is None for r in policy['rules']):continue
            relevant=[r for r in policy['rules']if r['metric']==spec['id'] and r['severity']=='blocked'
                      and applies(r,f['context'])is True]
            bounds=[r['limit']for r in relevant]
            if spec.get('scale') and profile.get(spec['scale']):bounds.append(profile[spec['scale']]*spec['factor'])
            bounds.extend(v for _,v,grade in scoped_limits(case,pid,spec)if grade=='blocked')
            if not bounds:continue
            if spec['op']=='min':lo=max(lo,max(bounds))
            else:hi=min(hi,min(bounds))
            if lo>hi:
                findings.append(item('make',pid,'blocked','rule.no_interval','约束与参数许可范围没有交集。',
                            '退回构型或调整工艺。',parts=[pid],issue_id=m['id']))
            elif not lo<=v<=hi:
                if spec['id'] in p and not m.get('whole_part'):
                    findings.append(item('make',pid,'unknown','rule.owner_alias','局部改动可能影响整件极值。',
                                         '由 CAD 端核对参数范围和整件极值的联动。',parts=[pid],issue_id=m['id']))
                    continue
                requests.append(dict(part=pid,feature=m['id'],name=var['name'],old=v,proposed=min(hi,max(lo,v)),
                    allowed=[lo,hi],unit=spec['unit'],source_sha256=p.get('sha256'),case_sha256=digest(case),
                    owner='CAD',mode='proposal',requires=['owner_rebuild','remeasure','assembly','loads','slice']))
    for change in ctx.get('joining',{}).get('requests',[]):
        requests.append(dict(change,owner='CAD',case_sha256=digest(case),requires=['owner_rebuild','assembly','loads','slice']))
    versions=sorted({(f['engine']or '',f['version']or '')for f in external.values()})
    cfg=case.get('closure',{})
    limits={s['limit_key'] for s in specs.values()if 'limit_key'in s}
    pose=cfg.get('orientation',{}).get('parts',{})
    scoped={k:{n:v for n,v in p.items() if n in limits}for k,p in pose.items()if limits.intersection(p)}
    criteria={digest({n:r.get(n)for n in ('rule','limit','op','unit','source','severity')})
              for f in external.values()for r in f['outcomes']}
    selection=dict(policy,engines=versions,checks=case.get('rulebook',{}),external=sorted(criteria),
        local=cfg.get('localcheck',{}),orientation=scoped,deposition=case.get('deposition'),
        process_catalog_sha256=digest(read(ASSETS/'process_tests.json')),
        inventory=ctx.get('process_tests',{}).get('inventory_sha256'),
        joining=ctx.get('joining',{}).get('catalogue_sha256'))
    ctx['rule_decisions']=results
    if 'process' in case.get('dfma',{}):
        selection['process']=case['dfma']['process']
    return dict(schema='simplecam.rules/1',case_sha256=digest(case),selection=selection,active_sha256=digest(selection),
        facts=facts,external=external,interfaces=links,decisions=results,proposals=requests,physical_release=False)

def finalize(book,findings):
    """Retain per-check coverage as well as the engine-specific measurement inventory."""
    book['summary']=dict(external_coverage=dict(Counter(v['coverage']for p in book['external'].values()for v in p['outcomes'])),
        local_coverage=dict(Counter(r['coverage']for r in book['decisions'])),facts=len(book['facts']),
        status=dict(Counter(f['status']for f in findings)))
    book['checks']=[{k:f[k]for k in ('target','question','code','status','issue_id','owner')if k in f}for f in findings]
    book['result_sha256']=digest(book)

def addons(case,ctx,stage,findings):
    from . import joining,process_tests
    ctx['findings']=findings
    data={}
    def add(key,doc):
        data[key]=ctx[key]=doc
        findings.extend(doc['findings'])
    add('joining',joining.analyze(case,ctx))
    if stage=='check' and (case.get('deposition')is not None or 'slicing'in ctx.get('results',{})):
        from . import deposition
        add('deposition',deposition.analyze(case,ctx))
    # Establish bound evidence before rule.required. Plan any new coupons only
    # after applying scoped design rules, so a known limit does not create a task.
    base=ctx.get('process_tests') or process_tests.apply(case,ctx)
    findings.extend(base['findings'])
    data['rules']=evaluate(case,ctx,stage,findings)
    data['process_tests']=ctx['process_tests']=process_tests.analyze(case,ctx,decisions=data['rules']['decisions'])
    return data
