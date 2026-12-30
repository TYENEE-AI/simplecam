"""Owner-supplied feature graph. Keep the modelling kernel and solver on their own side."""
from copy import deepcopy
from .common import digest,key_by_id,require,number

from . import authority

def bind(case,drivers):
    """Compile the owner's complete use list into the existing paired dimension solver."""
    out=deepcopy(case)
    out.setdefault('dfma',{})['drivers']=deepcopy(drivers)
    graph(out,write=True)
    return out

def graph(case,*,write=False):
    rows=case.get('dfma',{}).get('drivers',[])
    require(isinstance(rows,list),'driver manifest must be a list')
    parts=key_by_id(case['parts']); fits=key_by_id(case.get('fits',[]))
    names=set();used=set();sites=set();links=[]
    for row in rows:
        pid,name=row['part'],row['name']
        ref=(pid,name)
        require(pid in parts and not parts[pid]['stock'] and ref not in names and
                isinstance(name,str) and name.strip(),'locked or duplicate driver')
        names.add(ref)
        lo,hi=row['limits_mm']
        require(number(lo) and number(hi) and 0<lo<=hi,'invalid driver limits')
        uses=row['uses']
        require(isinstance(uses,list) and uses and authority.resolve(case) is not None and
                row.get('complete') is True and isinstance(row.get('auto',False),bool),
                'owner must enumerate all references')
        val=None
        for use in uses:
            fid=use['fit']
            require(fid in fits and fid not in used,'unknown or duplicate driven fit')
            used.add(fid)
            f=fits[fid]
            require(all(isinstance(use.get(k),str) and use[k].strip() for k in ('feature','datum','surface')),
                    'missing feature, datum or functional surface')
            site=(pid,use['feature'],use['surface'],use['datum'])
            require(site not in sites,'repeated feature site')
            sites.add(site)
            require(f['model']=='pair' and f['parts'][0]==pid and len(f['parts'])==2 and
                    len(f.get('features',[]))==2,'need both mating features')
            a,b=f['features']
            require([a['part'],b['part']]==f['parts'] and a['hole'] is True and b['hole'] is False
                    and [a['mm'],b['mm']]==f['values_mm'] and number(a['mm']) and lo<=a['mm']<=hi and
                    (val is None or val==a['mm']),'inconsistent driver dimension')
            val=a['mm']
            param=dict(part=pid,name=name,index=0,limits_mm=[lo,hi])
            if write and 'parameter' not in f:f['parameter']=param
            require(f.get('parameter')==param,'parameter and native driver disagree')
            links.append(dict(**use,part=pid,name=name,value_mm=val,limits_mm=[lo,hi],
                              witness_sha256=digest(f['features']),auto=row.get('auto',False)))
    for fid,f in fits.items():
        par=f.get('parameter',{})
        if (par.get('part'),par.get('name')) in names:require(fid in used,'missing shared use')
    return links

def route(case,report):
    """Repair a known conflict quantity before considering partition or pose changes."""
    hard=[f for f in report['findings'] if f['status']=='blocked']
    edits=report['edits'];fits=key_by_id(case.get('fits',[]))
    affected={k for f in hard if f['code'].startswith(('fit.','parameter.'))
              for k in f.get('interfaces',[f['target']]) if k in fits}
    if not affected:return {}
    def reply(action,owner,scope):
        return dict(action=action,owner=owner,interfaces=sorted(scope),
                    parts=sorted({p for k in scope for p in fits[k]['parts']}),
                    causes=[dict(fit=f['target'],code=f['code'],budget_mm=f.get('budget_mm'))
                            for f in hard if f['target'] in scope])
    if any(f['code'] in ('parameter.empty','fit.empty') for f in hard):
        return reply('revise_interface','Agent',affected)
    if any(f['code']=='fit.profile' and f['target'] in affected for f in report['findings']) or any(
            f['code'] not in ('fit.margin','fit.nominal','parameter.range') for f in hard if f['target'] in affected):
        return reply('verify_interface',authority.owner(case),affected)
    missing={k for k in affected if not fits[k].get('parameter')}
    if missing:
        return dict(reply('bind_parameters',authority.owner(case),missing),
                    require=['owner','part','name','limits_mm','complete','uses[fit,feature,datum,surface]'])
    covered={k for e in edits['assignments'] for k in e['interfaces']}
    if not affected<=covered:return reply('verify_interface',authority.owner(case),affected)
    if any(f['target'] not in covered or f['code'] not in ('fit.margin','fit.nominal','parameter.range')
           for f in hard):return reply('resolve_dependencies','Agent',affected)
    return dict(reply('parameters',authority.owner(case),covered),proposal=edits,
                invalidate=['STEP','fits','paths','loads','slicing','first_article'])

def causal(old,new,spec,bindings,blockers):
    """Require at least one local design lever per blocker. This is a hypothesis only."""
    changes=[]
    def group(opt,k):
        return next(g for g in opt['groups'] if k in g['members'])
    for f in blockers:
        ids={k for k,p in bindings.items() if p in f.get('parts',[f['target']])}
        joints=[j for j in spec['interfaces'] if j['id']==f['target']]
        if not joints:joints=[j for j in spec['interfaces'] if ids.intersection(j['pair'])]
        axes={k for j in joints for k in j['pair']}|ids
        methods=[j['id'] for j in joints if old['methods'][j['id']]!=new['methods'][j['id']]]
        pose=[k for k in sorted(axes) if group(old,k).get('rotation')!=group(new,k).get('rotation')]
        seams=[k for k in sorted(axes) if group(old,k)['members']!=group(new,k)['members']]
        def step(opt,k):return next(((i,r['entry']) for i,r in enumerate(opt['steps']) if k in r['members']),None)
        paths=[k for k in sorted(axes) if step(old,k)!=step(new,k)]
        q=f['question']
        if not ((q=='retain' and methods) or (q=='make' and (pose or seams))
                or (q=='insert' and (paths or methods or seams))):return []
        changes.append(dict(code=f['code'],target=f['target'],joints=methods,poses=pose,
                            repartition=seams,installation=paths))
    return changes
