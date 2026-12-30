"""Local signed-error proposals for paired fits. Measurement records stay immutable."""
from collections import defaultdict
from pathlib import Path
from statistics import median
from . import coordination, fits, gauges, metrology
from .common import digest, key_by_id, number, require, sha, item, STATES

INVALIDATE=['STEP','native','fits','metrology','trial','assembly','motion','loads','orientation','slicing','first_article']


def trial_scope(case,fit_id):
    """The reference itself and owner mapping seal are excluded to avoid a self-reference."""
    fit=key_by_id(case['fits'])[fit_id]
    parts=key_by_id(case['parts'])
    machine=case['machine']
    require(fit['model']=='pair' and len(fit['parts'])==2,'paired fit required')
    require(all(number(machine['tolerances'][k]) and machine['tolerances'][k]>=0
                for k in ('printed','stock','offset')),'trial requires tolerance budget')
    require(all(gauges.text_id(machine.get(k)) for k in ('device_id','plate','model'))
            and all(number(machine.get(k)) and machine[k]>0 for k in ('nozzle_mm','layer_mm'))
            and gauges.fingerprint(machine.get('preset_sha256')),'trial requires machine and process identity')
    members=[]
    for k in fit['parts']:
        p=parts[k]
        require(gauges.fingerprint(p.get('sha256')),'trial requires both part identities')
        if not p['stock']:
            require(all(gauges.text_id(p.get(f)) for f in ('material','lot','conditioning'))
                    and metrology.rotation(p['rotation']),'trial needs material, direction, lot and condition')
        members.append({a:b for a,b in p.items()if a not in ('file','dfm')})
    targets=[{k:v for k,v in t.items()if k!='case_sha256'}for t in case.get('metrology',{}).get('targets',[])if t['fit']==fit_id]
    binding=dict(project=case['project'],revision=case['revision'],machine=machine,
                 fit=fit,members=members,targets=targets,
                 recipe_sha256=digest(case.get('assembly',{})),
                 manufacturing_sha256=digest(case.get('closure',{}).get('slicing',{})),
                 owner_sha256=digest(case.get('dfma',{})))
    return dict(scope=binding,scope_sha256=digest(binding))


def _trials(case,root,selected):
    trials=defaultdict(list);seen=set()
    for ref in case.get('learning_trials',[]):
        file=root/ref['file']
        require(sha(file)==ref['sha256'],'changed trial record')
        t=gauges.clean_read(file)
        require(t['schema']=='simplecam.fit-trial/1' and t['origin']=='observed' and
                t['outcome'] in ('tight','loose','blocked','smooth') and
                all(gauges.text_id(t.get(k)) for k in ('operator','observed_at','run_id','specimen')),
                'incomplete observed trial')
        fid=t['fit'];key=(fid,t['run_id'],t['specimen'])
        require(key not in seen and fid in selected,'duplicate or unrelated trial')
        seen.add(key)
        marker=trial_scope(case,fid)
        require(t['scope_sha256']==marker['scope_sha256'],'stale trial')
        for p in marker['scope']['members']:
            orig=key_by_id(case['parts'])[p['id']]
            require(Path(orig['file']).suffix.lower() in ('.step','.stp') and
                    sha(root/orig['file'])==p['sha256'],'trial STEP identity')
        trials[fid].append(dict(t,record_sha256=ref['sha256']))
    return trials


def _envelope(readings):
    """Do not remove instrument uncertainty by averaging. Bounds are observed, not guaranteed."""
    raw=[x['delta_mm'] for x in readings]
    return dict(n=len(readings),bias_mm=round(median(raw),9),raw_mm=[min(raw),max(raw)],
                max_uncertainty_mm=max(r['uncertainty_mm'] for r in readings),
                signed_mm=[round(fn(x['delta_mm']+s*x['uncertainty_mm'] for x in readings),9)
                           for s,fn in [(-1,min),(1,max)]])


def _estimate(target,records):
    samples=[];directions=defaultdict(list)
    for data in records:
        for b in data['bands']:
            if b['id'] not in target['features']:continue
            require(all(b[k]==target[k]for k in ('kind','axis','nominal_mm')),'inconsistent source band')
            for row in b['readings']:
                entry=dict(row,feature=b['id'],run_id=data['run_id'],direction=b['direction'])
                samples.append(entry);directions[b['direction']].append(entry)
    require(samples,'no matching readings')
    return dict(**_envelope(samples),by_direction={d:_envelope(v) for d,v in directions.items()},
                source='coupon',readings=samples,part=target['part'],axis=target['axis'])


def _coupon_conflicts(records,bore,pin,gap):
    """Ladder outcomes apply only where both measured surfaces and nominal clearance agree."""
    if pin['source']!='coupon':return []
    ids=[{r['feature'] for r in x['readings']} for x in (bore,pin)]
    bad=[]
    for r in records:
        a,b=[[v for v in r['bands'] if v['id'] in group] for group in ids]
        for t in r['fit_results']:
            if (not t['all_smooth'] and abs(t['clearance_mm']-gap)<1e-8
                and any(x['part']==t.get('receiver') and x['index']==t.get('index') for x in a)
                and any(y['part']==t.get('probe') for y in b)):
                bad.append(dict(run_id=r['run_id'],test=t['id'],outcomes=t['outcomes']))
    return bad


def _forecast(f,target,parts,table,dev,applied,records):
    require(f['model']=='pair' and len(f['parts'])==2 and f['kind'] in ('locate','slide','rotate')
            and not f.get('hold') and not f.get('requires_profile'),'only eligible round clearance pairs')
    require(all(number(f.get(k)) for k in ('min_mm','max_mm')) and number(target) and
            0<=f['min_mm']<=target<=f['max_mm'],'declare a clearance target within unchanged limits')
    members=f['parts']
    require(len(set(members))==2 and not parts[members[0]]['stock'],'editable receiving feature required')
    require(not any(f['id'] in p.get('uses',[]) for p in table.values() if p['model']=='pitch'),
            'coupled pitch needs a separate constraint model')
    if 'source_hashes' in f:
        require(f['source_hashes']=={k:parts[k]['sha256'] for k in members},'fit no longer matches source')
    sides=[]
    for k,kind in zip(members,('bore','pin')):
        if parts[k]['stock']:
            s=dev['stock']
            sides.append(dict(part=k,source='stock_budget',signed_mm=[-s,s],bias_mm=0))
        else:
            hit=[t for t in applied['targets'] if t['part']==k and t['fit']==f['id'] and t['kind']==kind]
            require(len(hit)==1,'missing exact measurement for '+k)
            sides.append(_estimate(hit[0],records))
    a,b=f['values_mm']
    receiver,pin=sides
    # Sum worst sides independently. Samples at the same print position are not independent runs.
    low=receiver['signed_mm'][0]-pin['signed_mm'][1]
    high=receiver['signed_mm'][1]-pin['signed_mm'][0]
    bias=receiver['bias_mm']-pin['bias_mm']
    budget=fits.interval(f,parts,dev,table,applied)
    # Keep the original symmetric design screen, even when signed samples look better.
    lo=max(budget['first_min_mm'],b+f['min_mm']+2*dev['offset']-low)
    hi=min(budget['first_max_mm'],b+f['max_mm']-high)
    return dict(fit=f['id'],target_mm=target,parts=members,receiver=receiver,pin=pin,
                coupon_conflicts=_coupon_conflicts(records,receiver,pin,a-b),
                gap_bias_mm=round(bias,9),signed_gap_error_mm=[round(low,9),round(high,9)],
                expected_gap_mm=round(a-b+bias,9),
                observed_gap_window_mm=[round(a-b+low-2*dev['offset'],9),round(a-b+high,9)],
                inverse_mm=round(b+target-bias,9),first_min_mm=round(lo,9),first_max_mm=round(hi,9),
                budget_mm=budget)


def analyze(case,ctx,*,settings=None):
    """Return a detached suggestion per authorized CAD driver. Never dispatch a build."""
    findings=[];proposals=[];pairs={};sources=[];trials={};mode=None
    mark=digest(case)
    def add(status,kind,fid,ids,detail,action):
        findings.append(item('fit',fid,status,'learning.'+kind,detail,action,parts=ids))
    try:
        opts=case['dfma']['learning'] if settings is None else settings
        require(isinstance(opts,dict) and set(opts)=={'targets'} and opts['targets'],'explicit learning targets required')
        selected={}
        for spec in opts['targets']:
            require(set(spec)=={'fit','target_mm'} and spec['fit'] not in selected and number(spec['target_mm']),
                    'duplicate or invalid learning target')
            selected[spec['fit']]=spec['target_mm']
        root=Path(ctx['root']);table=key_by_id(case['fits']);parts=key_by_id(case['parts'])
        require(set(selected)<=table.keys(),'unknown learning fit')
        for k in {i for fid in selected for i in table[fid]['parts']}:
            p=parts[k]
            if p['stock'] or ctx.get('stage')=='check':
                require(sha(root/p['file'])==p['sha256'],'missing or changed part '+k)
        trials=_trials(case,root,selected)
        for fid,observed in trials.items():
            outcomes=sorted({x['outcome']for x in observed})
            state='blocked' if 'blocked' in outcomes else 'warning' if outcomes==['smooth'] else 'unknown'
            add(state,'trial',fid,table[fid]['parts'],'实配记录 '+', '.join(outcomes),
                '核对操作者、试件和装配方向。手感不得换算成尺寸或保持力。')
        if 'metrology' not in case:
            add('unknown','measurements','@learning',[],'缺少相同工艺的孔销记录。','采集同向试片并在本版工单中绑定适用位置。')
        else:
            applied=metrology.resolve(case,root)
            mode=applied['mode']
            require(applied['scope']['process']=='fdm','unsupported process')
            require(all(x.get('profile','round')=='round' for x in case['metrology']['targets']
                        if x['fit'] in selected),'unsupported measurement profile')
            records=[gauges.load(x,root) for x in applied['records']]
            sources=[dict(record_sha256=ref['sha256'],**{k:r[k]for k in
                      ('origin','scope_sha256','kit_sha256','observations_sha256','run_id','specimens','warnings','fit_results')})
                     for ref,r in zip(applied['records'],records)]
            dev=case['machine']['tolerances']
            require(all(number(x) and x>=0 for x in dev.values()),'invalid tolerances')
            links=coordination.graph(case)
            groups=defaultdict(list)
            for u in links:groups[(u['part'],u['name'])].append(u)
            for fid,t in selected.items():
                f=table[fid];ids=f['parts']
                try:pairs[fid]=_forecast(f,t,parts,table,dev,applied,records)
                except (KeyError,TypeError,ValueError,IndexError) as exc:
                    add('unknown','missing',fid,ids,str(exc)[:180],'补齐双侧读数、功能限值和位置映射，复杂配合另建模型。')
                    continue
                if not any(u['fit']==fid for u in links):
                    add('unknown','binding',fid,ids,'尚未绑定完整的可改 CAD 参数。','由 CAD 端声明参数、全部用途和允许区间。')
            for (pid,name),uses in groups.items():
                keys=sorted(u['fit']for u in uses)
                if not set(keys).intersection(selected):continue
                old=uses[0]['value_mm']
                lo,hi=uses[0]['limits_mm']
                item0=dict(part=pid,name=name,interfaces=keys,old_mm=old,new_mm=None,investigation_mm=None,
                           case_sha256=mark,invalidate=INVALIDATE,source_sha256=parts[pid].get('sha256'))
                missing=sorted(set(keys)-pairs.keys())
                state='unknown';reasons=[]
                if missing:
                    disposition='incomplete';reasons.append('missing_uses')
                else:
                    estimates=[pairs[k]for k in keys]
                    lo=max(lo,max(t['first_min_mm'] for t in estimates))
                    hi=min(hi,min(t['first_max_mm'] for t in estimates))
                    if lo>hi:
                        disposition='blocked';state='blocked';reasons.append('empty_intersection')
                    else:
                        optimum=median([t['inverse_mm']for t in estimates])
                        value=max(lo,min(hi,round(optimum,9)))
                        item0.update(investigation_mm=value)
                        conflict=any(x['outcome']!='smooth'for k in keys for x in trials.get(k,[]))
                        if settings is not None:reasons.append('shadow')
                        if mode!='matched_lot':reasons.append(mode)
                        if conflict:reasons.append('trial_conflict')
                        if applied['warnings']:reasons.append('campaign_warning')
                        if any(t['coupon_conflicts'] for t in estimates):reasons.append('coupon_conflict')
                        if not all(x['auto']for x in uses):reasons.append('not_authorized')
                        if mode!='matched_lot' or settings is not None:disposition='scenario'
                        elif reasons:disposition='requires_approval'
                        elif abs(old-value)<1e-9:disposition='no_change';state='warning'
                        else:
                            disposition='candidate';state='warning';item0.update(new_mm=value)
                item0.update(mode=disposition,low=lo,high=hi,missing=missing,reasons=reasons)
                proposals.append(dict(item0,proposal_sha256=digest(item0)))
                add(state,'driver',keys[0],[pid],name+' · '+disposition,
                    '共享参数无交集，返回定位方案或工艺评审。' if disposition=='blocked' else
                    '仅供设计试算。核对同批、全部引用和授权，改版后重新测量，原读数不适用于新名义值。')
    except (ValueError,KeyError,TypeError,IndexError,OSError,AttributeError) as exc:
        proposals=[]
        add('blocked','evidence','@learning',[],str(exc)[:180],'核验证据、版本和制造范围，拒绝沿用失效引用。')
    return dict(schema='simplecam.learning/1',case_sha256=mark,mode=mode,shadow=settings is not None,sources=sources,pairs=pairs,
                trials=dict(trials),proposals=proposals,findings=findings,
                status=max((x['status']for x in findings),key=STATES.index,default='unknown'),
                physical_release=False,print_authorized=False,compensation_applied=False)
