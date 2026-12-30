"""Optional co-design stages. All proposals are detached from the approved recipe."""
from copy import deepcopy
from importlib import import_module
from .common import digest,item,read,require,save,sha,STATES

SERVICES={'planning':('planner','plan','insert'),'kinematics':('kinematics','analyze','operate'),
          'coupling':('coupling','analyze','operate'),'travel':('travel','analyze','operate')}
EXTENSIONS={'calibration':('calibration','analyze','fit'),'orientation':('orientation','analyze','make'),
            'intent':('intent','analyze','fit'),
            'localcheck':('localcheck','analyze','make'),
            'connections':('connections','analyze','retain'),'contacts':('contacts','analyze','operate'),
            'slicing':('slicing','analyze','make')}


def previous_report(path,case):
    if not path:return None
    report=read(path)
    seal=report.pop('report_sha256')
    require(report['project']==case['project'] and report['schema']=='simplecam.report/1'
            and seal==digest(report),'unrelated previous report')
    report['report_sha256']=seal
    return report


def run(case,ctx,previous,force=False):
    settings=deepcopy(case.get('codesign',{}))
    require(isinstance(settings,dict) and set(settings)<=SERVICES.keys(),'unknown codesign stage')
    options=case.get('closure',{})
    require(isinstance(options,dict) and set(options)<=EXTENSIONS.keys()|{'repair'},'unknown closure stage')
    if force or 'closure' in case:
        for key in SERVICES:settings.setdefault(key,{})
    if 'travel' in settings or 'coupling' in settings:
        settings.setdefault('kinematics',{})
    saved=previous_report(previous,case)
    state=dict(ctx,previous=saved)
    root=ctx['out']
    label=digest(case)
    data=dict(schema='simplecam.codesign/1',case_sha256=label,physical_release=False,
              stages={},artifacts={})
    findings=[]
    previous_stages=((saved or {}).get('codesign') or {}).get('stages',{})
    ctx['results']=state
    for key in ['calibration',*SERVICES,'orientation','localcheck','connections','contacts','intent','slicing']:
        if key not in settings and key not in options:continue
        module,method,question=(SERVICES|EXTENSIONS)[key]
        try:
            require(isinstance((settings|options)[key],dict),key+' must be an object')
            if key=='travel' and state.get('calibration',{}).get('overrides'):
                from .calibration import apply
                apply(settings[key],ctx['profile'],state['calibration'])
            fn=getattr(import_module('.'+module,__package__),method)
            result=fn(case if key=='intent' else dict(case,codesign=settings),state)
            require(result.get('status') in STATES and result.get('findings'),key+' missing conclusion')
            digest(result)
        except Exception as exc:
            result=dict(status='unknown',findings=[item(question,'@'+key,'unknown',
                'codesign.'+key,type(exc).__name__+' '+str(exc)[:250],
                '检查运行环境、实例、几何版本与输入。未完成的计算不予放行。')])
        state[key]=result
        findings.extend(result['findings'])
        token=digest(result)
        stage=dict(status=result['status'],result_sha256=token)
        if previous_stages:
            stage['changed']=previous_stages.get(key,{}).get('result_sha256')!=token
        data['stages'][key]=stage
        store=dict(result,case_sha256=label,physical_release=False)
        store["result_sha256"]=digest(store)
        f=root/(key+'.json')
        save(f,store)
        data['artifacts'][key]=dict(file=f.name,sha256=sha(f))
    for lost in sorted(previous_stages.keys()-(settings|options).keys()):
        findings.append(item((SERVICES|EXTENSIONS)[lost][2],'@'+lost,'unknown','codesign.omitted',
                             '上一轮已启用的检查在本轮缺失。','明确检查范围并重新计算。'))
    plan=state.get('planning',{})
    data['route']=dict(stats=plan.get('stats',{}),candidate=bool(plan.get('moves')),
                       applies_to='separate_proposal',obstructions=len(plan.get('blockers',[])))
    kin=state.get('kinematics',{})
    data['joints']=dict(ports=len(kin.get('ports',[])),candidates=len(kin.get('candidates',[])),
                     solved=len(kin.get('joints',[])),motions=[{k:m[k]for k in ('id','unit','samples','range','parts')}
                     for m in kin.get('motions',[])])
    # Keep the quantities needed for --previous without embedding frame and pair arrays twice.
    if 'coupling' in state:data['coupling']={k:v for k,v in state['coupling'].items()if k!='findings'}
    data['travel']=[{k:m[k] for k in ('id','counts','range','samples','checks','pair_poses','splits')}
                    for m in state.get('travel',{}).get('motions',[])]
    data['status']=max((f['status']for f in findings),key=STATES.index,default='unknown')
    save(root/'codesign.json',data)
    return data,findings,plan
