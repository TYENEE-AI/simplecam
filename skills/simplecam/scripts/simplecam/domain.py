"""Pre-CAD contracts only. No inferred edit permission, solver results or part geometry."""
from math import ceil
from .common import require, number, digest, key_by_id
from .obligations import _load_id, _unit
from . import synthesis

COSTS=('layer_force_N','section_shortfalls','section_volume_mm3','required_E_MPa')
STYLES=('web','ribbed','box')


from . import authority

def active(spec):
    return any(spec.get(k) for k in ('loads','variables')) or 'domain' in spec


def legacy(spec):
    return ('domain' not in spec and 'process' not in spec and
            not any('fit_ids' in v or 'uses' in v for v in spec.get('variables',[])) and
            not any(set(q)&{'failure_mode','surface','path','max_abs_z','method_limits'}
                    for q in spec.get('loads',[])))


def text(v):
    return isinstance(v,str) and bool(v.strip())


def prepare(spec,functions,joints,compiled,methods):
    """Validate references before enumeration, including inactive alternatives."""
    settings=spec.get('domain',{})
    require(isinstance(settings,dict) and set(settings)<={'sections','transmissions'},'unknown design domain')
    names=set();used=set();sites={}
    for (jid,m),d in (compiled or {}).get('interfaces',{}).items():
        for site in d.get('fit_ids',[]):
            require(sites.setdefault(site,jid)==jid,'duplicate fit site on different joints')
    for v in spec.get('variables',[]):
        ref=(v['function'],v['name'])
        require(text(v['name']) and ref not in names,'duplicate or invalid design variable')
        names.add(ref)
        if 'uses' in v:
            uses=v['uses']
            require(isinstance(uses,list) and all(isinstance(u,dict) and
                    all(text(u.get(k)) for k in ('fit','surface','feature','datum')) for u in uses)
                    and sorted(u['fit'] for u in uses)==sorted(v.get('fit_ids',[])),
                    'all variable sites require their own feature, surface and datum')
        if 'fit_ids' not in v:continue
        ids=v['fit_ids']
        require(isinstance(ids,list) and ids and all(text(i) for i in ids) and
                len(set(ids))==len(ids) and not used.intersection(ids),'duplicate or empty variable uses')
        require(all(k in sites and joints[sites[k]]['pair'][0]==ref[0] for k in ids),
                'unknown fit or wrong receiving function')
        used.update(ids)
    drives=key_by_id(settings.get('transmissions',[]))
    for r in drives.values():
        from .drive_plan import objective
        allowed={'id','diameter_fit','flat_fit','max_backlash_deg','max_rim_travel_mm',
                 'output_radius_mm','increment_mm','working_clearance_mm'}
        require(set(r)<=allowed and r.get('diameter_fit') in sites and r.get('flat_fit') in used
                and r['diameter_fit']!=r['flat_fit'] and objective(r) is not None,
                'drive needs fixed bore, editable flats and a declared objective')
        f=joints[sites[r['flat_fit']]]['pair']
        require(joints[sites[r['diameter_fit']]]['pair']==f and 'stock_sha256' in functions[f[1]],
                'drive sections must share the same receiver and stock shaft')
        synthesis.dimensions(r,['increment_mm'])
        if 'working_clearance_mm' in r:synthesis.dimensions(r,['working_clearance_mm'],{'working_clearance_mm'})
    loads={_load_id(q):q for q in spec.get('loads',[])}
    for q in loads.values():
        node=q['target'];path=q.get('path',[q['interface']] if 'interface' in q else [])
        require(isinstance(path,list) and ('path' not in q or path) and
                ('interface' not in q or path[0]==q['interface']),'start path at declared interface')
        visited={node}
        for jid in path:
            require(jid in joints and node in joints[jid]['pair'],'disconnected load path')
            node=next(k for k in joints[jid]['pair'] if k!=node)
            require(node not in visited,'cyclic load path')
            visited.add(node)
        require(all(text(q[k]) for k in ('surface','failure_mode','state') if k in q),
                'invalid surface, failure mode or assembly state')
        if 'max_abs_z' in q:
            require(number(q['max_abs_z']) and 0<=q['max_abs_z']<=1 and text(q.get('source'))
                    and 'stock_sha256' not in functions[q['target']],'sourced print-axis limit required')
        for jid,limits in q.get('method_limits',{}).items():
            require(jid in path and isinstance(limits,dict) and limits,'method bound needs a declared path')
            for method,b in limits.items():
                require(method in joints[jid].get('methods',methods) and isinstance(b,dict)
                        and set(b)=={'max_N','source'} and text(b['source']) and number(b['max_N'])
                        and b['max_N']>0,'sourced positive method limit required')
    sections=settings.get('sections',[])
    require(isinstance(sections,list) and len(sections)<=len(loads),'invalid section alternatives')
    slots=set();occupied=set();styles=[]
    for s in sections:
        fields={'load','surface','span_mm','width_mm','depth_mm','wall_mm'}
        require(isinstance(s,dict) and fields<=s.keys()<=fields|{'styles','E_MPa','source'}
                and s['load'] in loads and s['load'] not in slots,'unique load per local section')
        q=loads[s['load']];target=functions[q['target']];site=(q['target'],s['surface'])
        require('stock_sha256' not in target and text(s['surface']) and
                q.get('surface',s['surface'])==s['surface'] and site not in occupied,
                'one editable section per named load surface')
        slots.add(s['load']);occupied.add(site)
        synthesis.dimensions(s,['span_mm','width_mm','depth_mm','wall_mm'])
        require(2*s['wall_mm']<min(s['width_mm'],s['depth_mm']),'no section core')
        if 'E_MPa' in s:
            require(number(s['E_MPa']) and s['E_MPa']>0 and text(s.get('source')) and
                    q.get('limit_mm') is not None,'screening modulus needs a source and displacement limit')
        variants=s.get('styles',list(STYLES))
        require(isinstance(variants,list) and variants and len(set(variants))==len(variants)
                and set(variants)<=set(STYLES),'unknown or repeated section')
        styles.append(variants)
    return styles


def drive_constraints(spec,sites,links,by_id,dev,needs,conflicts):
    """Reuse the assembly solver on a declared, constant bore and one shared flat driver."""
    from .drive_plan import objective
    from .transmission import flat_window
    limits=[];steps=set()
    for r in spec.get('domain',{}).get('transmissions',[]):
        flat=r['flat_fit'];dia=r['diameter_fit'];k=r['id']
        if flat not in sites:continue
        if flat not in by_id or dia not in by_id:
            conflicts.append(dict(reason='missing_drive_section',id=k));continue
        a,b=[links[by_id[z]].get('fit') for z in (dia,flat)]
        if not a or not b:needs.append(k+'/drive_tolerance');continue
        require(a['owner_window_mm'][0]==a['owner_window_mm'][1],'constant bore required for drive synthesis')
        t,e,o=[dev[z] for z in ('printed','stock','offset')]
        d,w=a['outer_mm'],b['outer_mm']
        target=objective(r);clearance=r.get('working_clearance_mm',0)
        if d-e<=w+e or w<=e or a['budget']['low']<2*clearance-1.e-8:
            conflicts.append(dict(reason='drive_profile_or_radial_clearance',id=k));continue
        window=flat_window(d,w,a['inner_mm'],t,e,o,b['budget'],target)
        if not window:
            conflicts.append(dict(reason='drive_window_empty',id=k,limit_deg=target,
                                  return_to=['review_method','review_tolerance','review_geometry']))
            continue
        limits.append(dict(source='drive',id=k,fit_ids=[flat,dia],range_mm=window,limit_deg=target))
        steps.add(r['increment_mm'])
        needs.append(k+'/drive_section')
    require(len(steps)<=1,'common drive variable needs one increment')
    return limits,next(iter(steps),None)


def dimensions(spec,row,functions,dev,needs,conflicts):
    """Intersect once for each independent receiver variable, including every declared site."""
    links=row.get('synthesis',{}).get('interfaces',{})
    by_id={site:k for k,r in links.items() for site in r.get('fit_ids',[])}
    parts={k:dict(stock='stock_sha256'in f) for k,f in functions.items()}
    out=[];reserved=set();unbound=set();owners=set()
    for v in spec.get('variables',[]):
        fid=v['function'];sites=v.get('fit_ids',[])
        part=next(g['members'][0] for g in row['groups'] if fid in g['members'])
        if (part,v['name']) in owners:
            conflicts.append(dict(reason='merged_driver_alias',function=fid,name=v['name']))
        owners.add((part,v['name']))
        record=dict(v,status='binding_required',owner=authority.canonical(spec['cad_provider']) if 'cad_provider' in spec else 'SolidCraft')
        out.append(record)
        if not sites:
            unbound.add(fid);needs.append(fid+'/bind/'+v['name']);continue
        keys=sorted({by_id[i] for i in sites if i in by_id})
        if set(sites)!={i for k in keys for i in links[k]['fit_ids']}:
            conflicts.append(dict(reason='incomplete_driver',variable=v,active=keys));continue
        reserved.update(keys)
        constraints=[dict(source='function',range_mm=v['limits_mm'])]
        missing=False
        for k in keys:
            d=links[k];r=d.get('fit')
            if r is None:missing=True;continue
            for key in ('owner','budget'):
                constraints.append(dict(source=key,joint=k,fit_ids=d['fit_ids'],range_mm=r[key+'_window_mm']))
        step=None
        if spec.get('domain',{}).get('transmissions'):
            extra,step=drive_constraints(spec,sites,links,by_id,dev,needs,conflicts)
            constraints.extend(extra)
        low=max(constraints,key=lambda d:d['range_mm'][0]);high=min(constraints,key=lambda d:d['range_mm'][1])
        a,b=low['range_mm'][0],high['range_mm'][1]
        record['constraints']=constraints
        if a>b:
            conflicts.append(dict(reason='empty_domain',variable=v,core=[low,high],gap_mm=a-b,
                                  return_to=['review_split','review_method','review_tolerance']))
            continue
        record.update(status='missing_tolerance' if missing else 'candidate')
        if not missing:
            value=(a+b)/2
            if step is not None:
                value=round(ceil((a-1.e-10)/step)*step,9)
                if value<a-1.e-9 or value>b+1.e-9:
                    conflicts.append(dict(reason='drive_step_empty',variable=v,core=[low,high],increment_mm=step))
                    continue
                record.update(increment_mm=step)
            record.update(feasible_mm=[a,b],value_mm=value)
        for k in keys:
            d=links[k]
            if missing:
                d.pop('fit',None);d.pop('guide',None)
                d['binding_required']=True;continue
            method=spec['synthesis']['interfaces'][k][d['method']]
            rule={**method['fit'],'inner_range_mm':[value,value]}
            rule.pop('inner_mm',None)
            result=synthesis.fit_window(rule,d['pair'],parts,dev)
            d['fit']=dict(result,owner_window_mm=d['fit']['owner_window_mm'],feasible_mm=[a,b])
            if 'stop' in method:
                d['guide']=synthesis.guide(method['stop'],result,dev)
                if d['guide'].get('conflict'):conflicts.append(dict(reason=d['guide']['conflict'],joint=k))
    for k,d in links.items():
        if d['pair'][0] in unbound and k not in reserved and 'fit' in d:
            d.pop('fit');d.pop('guide',None)
            d['binding_required']=True
    return out


def structure(s,style,q):
    """Compare idealized prismatic sections at identical transverse tip force, not strength."""
    b,h,t,L=(s[k] for k in ('width_mm','depth_mm','wall_mm','span_mm'))
    # Flat strip, centred I-section and closed box, respectively.
    outer=t if style=='web' else h
    cut={'web':0,'ribbed':b-t,'box':b-2*t}[style]
    area=b*outer-cut*(h-2*t)
    inertia=(b*outer**3-cut*(h-2*t)**3)/12
    record=dict(s,style=style,target=q['target'],volume_mm3=area*L,I_mm4=inertia,
                envelope_mm=[L,b,outer],assumption='transverse_tip_cantilever',
                verify=['locate_section','load_frame','keepouts','local_buckling','slice','static_check'])
    if q.get('limit_mm') is not None:
        E=q['N']*L**3/(3*q['limit_mm']*inertia)
        record.update(required_E_MPa=E)
        if 'E_MPa' in s:record.update(shortfall=E>s['E_MPa'])
    return record


def evaluate(spec,row,styles,functions,joints,dev):
    """Mutate only the candidate. Hard exclusion requires an explicit owner constraint."""
    needs=row['pending'];cost=row['cost'];issues=[]
    variables=dimensions(spec,row,functions,dev,needs,issues)
    groups={k:g for g in row['groups'] for k in g['members']}
    loads={_load_id(q):q for q in spec.get('loads',[])}
    sections=[];tasks=[]
    for s,style in zip(spec.get('domain',{}).get('sections',[]),styles):
        q=loads[s['load']];target=q['target'];section=structure(s,style,q)
        dims=sorted(h-l for l,h in zip(*functions[target]['box_mm']))
        if any(size>dim+1e-8 for size,dim in zip(sorted(section['envelope_mm']),dims)):
            issues.append(dict(reason='section_envelope',load=s['load'],style=style))
        needs.append(target+'/section/'+s['surface'])
        sections.append(section)
    for k,q in loads.items():
        fid=q['target'];g=groups[fid];axis=_unit(q['direction'])
        z=abs(sum(a*b for a,b in zip(g['rotation'][2],axis))) if not g['stock'] else None
        if z is not None and z>q.get('max_abs_z',1)+1e-8:
            issues.append(dict(reason='load_axis',load=k,up=g['up'],actual=z,allowed=q['max_abs_z'],
                               source=q['source']))
        path=q.get('path',[q['interface']] if 'interface' in q else [])
        # Neighbour joints are questions to investigate. Never assign force shares to them.
        local=path or [i for i,j in joints.items() if fid in j['pair']]
        chain=[]
        for jid in local:
            method=row['methods'][jid];limits=q.get('method_limits',{}).get(jid,{})
            b=limits.get(method)
            if b and q['N']>b['max_N']:
                issues.append(dict(reason='method_limit',load=k,joint=jid,method=method,N=q['N'],**b))
            if limits and not b:needs.append(jid+'/method_limit/'+k)
            chain.append(dict(joint=jid,method=method,pair=joints[jid]['pair'],bound=b,
                    check={'screw':'preload_slip','connector':'stop_pullout','integral':'root_bending',
                           'snap':'arm_recovery','adhesive':'peel'}.get(method,'contact')))
        section=next((s for s in sections if s['load']==k),None)
        surface=q.get('surface',q.get('region')) or (section and section['surface'])
        task=dict(load=k,target=fid,owner='SimpleCAE',requirement=q,up=g.get('up'),members=g['members'],
                  failure_mode=q.get('failure_mode'),surface=surface,state=q.get('state','operate'),
                  force_world_N=[n*q['N'] for n in axis],abs_z=z,layer_force_N=None if z is None else z*q['N'],
                  required_stiffness_N_mm=q['N']/q['limit_mm'] if q.get('limit_mm') else None,
                  path_declared=bool(path),connections=chain,section=section and section['style'],
                  status='review_required')
        tasks.append(dict(task,task_sha256=digest(dict(task,geometry=section,material=g.get('material')))))
        needs.append(fid+'/load/'+k)
        if not path:needs.append(fid+'/path/'+k)
        if not surface:needs.append(fid+'/surface/'+k)
        if not q.get('failure_mode'):needs.append(fid+'/failure_mode/'+k)
    cost.update(layer_force_N=round(sum(t['layer_force_N'] or 0 for t in tasks),8),
                section_shortfalls=sum(s.get('shortfall',False) for s in sections),
                section_volume_mm3=round(sum(s['volume_mm3'] for s in sections),8),
                required_E_MPa=round(max((s.get('required_E_MPa',0) for s in sections),default=0),8))
    row['domain']=dict(variables=variables,loads=tasks,sections=sections,physical_release=False)
    return issues
