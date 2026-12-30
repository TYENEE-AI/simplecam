"""Data-only rule catalog, scope matching and immutable offline rule changes."""
from pathlib import Path
import json
from .common import digest,key_by_id,number,require,read,sha

ASSETS=Path(__file__).resolve().parents[2]/'assets'

def catalog():
    return read(ASSETS/'rules.json')

def screens(nozzle,layer):
    settings={'nozzle_mm':nozzle,'layer_mm':layer}
    return {m['id']:round(m['factor']*settings[m['scale']],6) if settings[m['scale']] else None
            for m in catalog()['metrics'] if 'scale'in m}

def nonempty(s):
    return isinstance(s,str) and bool(s.strip())

def check(rule):
    allowed={'id','metric','limit','scope','severity','source','version','unit','action'}
    require(set(rule)<=allowed and all(nonempty(rule[k])for k in ('id','source','version','action')),
            'rule identity, version, source and action required')
    spec=key_by_id(catalog()['metrics'])[rule['metric']]
    require(rule['severity'] in ('warning','blocked') and number(rule['limit']) and rule['limit']>0
            and rule['unit']==spec['unit'],'positive threshold, unit or severity')
    scope=rule['scope']
    require(isinstance(scope,dict) and scope.get('process')=='fdm' and set(scope)<={
        'process','model','nozzle_mm','layer_mm','material','role','lot','feature','plate','preset_sha256',
        'device_id','conditioning','direction','support','part','assembly_mode','duty'},'unsupported rule selector')
    if 'assembly_mode'in scope:
        require(scope['assembly_mode'] in ('in_place','separate'),'invalid assembly mode')
    if rule['metric']=='in_place_mm':
        require(scope.get('assembly_mode')=='in_place','print-in-place scope required')
    for k,v in scope.items():
        require((number(v) and v>0)if k in ('nozzle_mm','layer_mm')else
                (type(v)is bool if k=='support' else nonempty(v)),'invalid selector '+k)
    return spec

def applies(rule,context):
    """A missing context cannot satisfy a selector. A known mismatch takes precedence."""
    match=rule['scope']
    if any(context.get(k)is not None and context[k]!=v for k,v in match.items()):return False
    return True if all(context.get(k)is not None for k in match)else None

def meets(op,value,limit):
    return value>=limit-1e-7 if op=='min' else value<=limit+1e-7

def bound(ref,root):
    p=Path(root)/ref['file']
    require(sha(p)==ref['sha256'],'rule input changed')
    return read(p)

def verify(doc):
    body={k:v for k,v in doc.items() if k!='record_sha256'}
    require(doc['schema']=='simplecam.rule-change/1' and digest(body)==doc['record_sha256'],'rule change seal')
    rule=doc['rule']
    check(rule)
    require('part' not in rule['scope'],'a library rule cannot select a project part')
    log=doc['log']
    phases=[x['state']for x in log]
    require(phases and phases in (['candidate'],['candidate','trial'],['candidate','trial','active'],
        ['candidate','trial','active','retired']),'invalid lifecycle')
    parent=digest(rule)
    for event in log:
        require(event['parent']==parent and nonempty(event['actor']) and nonempty(event['reason']),'broken rule review')
        if event['state']=='trial':
            proof=event['validation']
            require(proof['controls']==controls(rule,proof['fixtures']) and proof['runs'] and
                    type(proof['measured']) is int and proof['measured']>=len(proof['changed']) and
                    all(x['report']in proof['runs'] and x['severity']==rule['severity'] and
                        not meets(check(rule)['op'],x['value'],rule['limit'])for x in proof['changed']) and
                    proof['catalog_sha256']==digest(catalog()),'unverified regression or engine change')
        if event['state']=='active':
            proof=log[1]['validation']
            require(event['reviewed']==digest(proof) and proof['controls']['ok'] and proof['measured']>0
                 and (not proof['changed'] or event.get('accept_changes') is True),'trial not approved')
        parent=digest(event)
    return phases[-1]

def select(case,root):
    cfg=case.get('rulebook',{})
    require(isinstance(cfg,dict)and set(cfg)<={'requirements','records','required','sections','tool_diameter_mm'},
            'unknown rulebook input')
    rules=list(cfg.get('requirements',[]))
    for r in rules:check(r)
    revisions={}
    for ref in cfg.get('records',[]):
        d=bound(ref,root)
        state=verify(d)
        k=d['rule']['id']
        require(k not in revisions,'specify a single head per rule')
        revisions[k]=dict(state=state,sha256=ref['sha256'])
        if state=='active':rules.append(d['rule'])
    require(not any(r['id'] in revisions for r in cfg.get('requirements',[])),'shadowed library rule')
    scene={}
    if ('process'in case.get('dfam',{}).get('spec',{}) or 'process'in case.get('dfma',{})):
        from .process_design import policy
        extra,proof=policy(case)
        if proof:
            rules.extend(extra)
            scene['process_selection']=proof
    key_by_id(rules)
    return dict(catalog_sha256=digest(catalog()),rules=rules,records=revisions,required=cfg.get('required',[]),**scene)

def controls(rule,rows):
    """Independent known-good and known-bad control measurements are both required."""
    spec=check(rule)
    key_by_id(rows)
    require({x['expected']for x in rows}=={'pass','fail'},'positive and negative controls required')
    mismatches=[]
    for x in rows:
        require(number(x['value']) and x['unit']==spec['unit'] and nonempty(x['source'])
            and applies(rule,x['context'])is True,'control outside verified scope')
        if meets(spec['op'],x['value'],rule['limit'])!=(x['expected']=='pass'):mismatches.append(x['id'])
    return dict(ok=not mismatches,failed=mismatches)

def regress(rule,fixtures,reports):
    spec=check(rule)
    wanted=controls(rule,fixtures)
    runs={};changed=[];measured=unknown=0
    for path in reports:
        rep=read(path);signature=rep.pop('report_sha256')
        require(rep['schema']=='simplecam.report/1' and digest(rep)==signature and
                rep['stage']=='check' and signature not in runs,'unique sealed review required')
        book=rep['rules']
        require(book['selection']['catalog_sha256']==digest(catalog()),'old rulebook, replay first')
        runs[signature]=dict(project=rep['project'],case_sha256=rep['case_sha256'])
        for f in book['facts']:
            if f['metric']!=rule['metric']:continue
            match=applies(rule,f['context'])
            if match is False:continue
            if not match or f['coverage']!='measured' or f['method']=='declaration' or not number(f['value']):unknown+=1;continue
            measured+=1
            if not meets(spec['op'],f['value'],rule['limit']):
                changed.append(dict(report=signature,part=f['context']['part'],feature=f['context'].get('feature'),
                                    value=f['value'],severity=rule['severity']))
    require(runs,'include prior reports')
    return dict(runs=runs,fixtures=fixtures,controls=wanted,changed=changed,measured=measured,
                unknown=unknown,catalog_sha256=digest(catalog()))

def advance(state,source,actor,reason,*,fixtures=None,reports=None,reviewed=None,accept_changes=False):
    if state=='candidate':
        rule=source
        check(rule)
        log=[]
    else:
        prior=verify(source);rule=source['rule'];log=source['log']
        require({'candidate':'trial','trial':'active','active':'retired'}.get(prior)==state,'illegal transition')
    event=dict(state=state,actor=actor,reason=reason,parent=digest(log[-1]if log else rule))
    if state=='trial':event['validation']=regress(rule,fixtures,reports)
    if state=='active':event.update(reviewed=reviewed,accept_changes=accept_changes)
    d=dict(schema='simplecam.rule-change/1',rule=rule,log=log+[event])
    d['record_sha256']=digest(d)
    verify(d)
    return d

def transition(args):
    d=advance(args.state,read(args.input),args.actor,args.reason,
            fixtures=read(args.controls) if args.controls else [],reports=args.reports or [],
            reviewed=args.reviewed,accept_changes=args.accept_changes)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf8')as stream:json.dump(d,stream,ensure_ascii=False,indent=2,allow_nan=False)
    proof=d['log'][-1].get('validation')
    return dict(state=verify(d),record=dict(file=str(args.out.resolve()),sha256=sha(args.out)),
                trial_sha256=digest(proof) if proof else None,physical_release=False)
