"""Length intervals from the bearing plane. All dimensions mm, forces N, modulus MPa."""
import math
from .common import require,item,number,STATES,key_by_id


def span(x,signed=False):
    if number(x):x=[x,x]
    require(isinstance(x,(list,tuple)) and len(x)==2 and all(map(number,x))
            and x[1]>=x[0] and (signed or x[0]>=0),'invalid interval')
    return x


def thread(r):
    """Female thread start is grip+lead. Male usable interval ends short of the tip."""
    L=span(r['length_mm'])
    layers=r['stack_mm']
    require(layers and L[0]>0,'missing clamp stack')
    stack=list(map(span,layers))
    recess=span(r.get('recess_mm',0))
    grip=[sum(v[i]for v in stack)-recess[1-i]for i in (0,1)]
    require(grip[0]>=0,'recess exceeds stack')
    depth=span(r['female_thread_mm'])
    entry=span(r.get('lead_mm',0))
    tip=span(r.get('tip_mm',0))
    plain=span(r.get('unthreaded_mm',0))
    required=span(r['min_engagement_mm'])[1]
    require(required>0 and L[0]>plain[1]+tip[1] and depth[0]>0,'thread limits')
    # Intersect male [plain,L-tip] and female [grip+entry,grip+entry+depth].
    # Minimum occurs at one of the two extremes of the female start.
    starts=[grip[i]+entry[i]for i in (0,1)]
    ends=L[0]-tip[1]
    minimum=min(max(0,min(ends,s+depth[0])-max(plain[1],s)) for s in starts)
    low=max(starts[1],plain[1])+required+tip[1]
    high=None
    bad=[]
    if minimum+1e-8<required:bad.append('engagement')
    result=dict(grip_mm=grip,engagement_min_mm=minimum,penetration_mm=[L[0]-grip[1],L[1]-grip[0]])
    kind=r['end']
    require(kind in ('blind','through'),'declare blind or through')
    if kind=='blind':
        bottom=span(r['hole_depth_mm'])[0]
        clearance=span(r['min_bottom_mm'])[1]
        result['bottom_min_mm']=bottom-L[1]+grip[0]
        high=bottom+grip[0]-clearance
        if high<L[1]-1e-8:bad.append('bottom')
    elif 'max_projection_mm' in r:
        high=starts[0]+depth[0]+span(r['max_projection_mm'])[0]
        if high<L[1]-1e-8:bad.append('projection')
    fixed_ok=depth[0]>=required and starts[0]+depth[0]-plain[1]>=required
    result['feasible_length_mm']=[low,high] if fixed_ok and (high is None or low<=high) else None
    result['issues']=bad
    result['catalogue_mm']=[v for v in r.get('available_lengths_mm',[])if
        fixed_ok and span(v)[0]>=low and (high is None or span(v)[1]<=high)]
    return result


def snap(r):
    """Small-deflection rectangular cantilever, imposed tip motion per arm."""
    L=span(r['beam_mm'])[0];t=span(r['thickness_mm'])[1]
    d=span(r['deflection_mm'])[1]
    limit=span(r['allowable_strain'])[0]
    k=span(r.get('strain_factor',1))[1]
    require(min(L,t,d,limit)>0 and limit<1 and k>=1,'strain model')
    valid=L/t>=5 and d/L<=.1
    eps=1.5*k*t*d/L**2
    need=max(math.sqrt(1.5*k*t*d/limit),10*d,5*t)
    result=dict(strain=eps,within_model=valid,required_beam_mm=need,
                max_thickness_mm=min(L/5,limit*L**2/(1.5*k*d)) if d/L<=.1 else None,
                issues=['strain'] if valid and eps>limit else [])
    if 'width_mm'in r and 'modulus_mpa'in r:
        require(span(r['modulus_mpa'])[0]>0 and span(r['width_mm'])[0]>0,'beam width or modulus')
        result['tip_reaction_max_N']=span(r['modulus_mpa'])[1]*span(r['width_mm'])[1]*t**3*d/(4*L**3)
    if 'engagement_mm'in r and 'min_engagement_mm'in r:
        undercut=span(r['engagement_mm'])[0]-span(r.get('set_mm',0))[1]
        result['recovered_overlap_mm']=undercut
        if undercut<span(r['min_engagement_mm'])[1]:result['issues'].append('overlap')
    return result


def axial_geometry(link,ctx):
    """Infer nominal coaxial overlap only, never assume thread lead or effective teeth."""
    from .geometry import step_shape
    import numpy as np
    def faces(key):
        shape=step_shape(ctx['parts'][key],ctx['root'])
        return [f for f in shape.faces() if f.geom_type.name=='CYLINDER']
    bolts,nuts=faces(link['bolt']),faces(link['nut'])
    matches=[]
    for a in bolts:
        line=a.axis_of_rotation
        o=np.array(tuple(line.position));u=np.array(tuple(line.direction))
        for b in nuts:
            if abs(a.radius-b.radius)>.02:continue
            axis=b.axis_of_rotation
            if abs(u@np.array(tuple(axis.direction)))<.999999:continue
            if np.linalg.norm(np.cross(np.array(tuple(axis.position))-o,u))>.02:continue
            def ends(f):
                z=[(np.array(tuple(v.center()))-o)@u for v in f.vertices()]
                require(z and max(z)>min(z),'degenerate journal')
                return float(min(z)),float(max(z))
            x,y=ends(a),ends(b)
            overlap=min(x[1],y[1])-max(x[0],y[0])
            if overlap>0:matches.append(dict(diameter_mm=2*a.radius,nominal_overlap_mm=overlap,
                exit_projection_mm=min(y[0]-x[0],x[1]-y[1]),axis=u.tolist(),origin_mm=o.tolist()))
    require(len(matches)==1,'missing or ambiguous coaxial interface')
    return matches[0]


def access(case,ctx,op,spec):
    """Test withdrawal in the assembled state, or driver entry at a named step."""
    from .geometry import vec,sweep
    kind=spec['kind'];points=spec['offsets_mm']
    require(len(points)>=2 and all(map(vec,points)),'continuous path required')
    inward=kind=='driver'
    require(kind in ('driver','withdraw') and points[-1 if inward else 0]==[0,0,0] and
            points[-1]!=points[0],'start/end in position')
    parts=dict(ctx['parts'])
    if inward:
        step=spec['step']
        moves=case['assembly']['moves']
        require(type(step)==int and 1<=step<=len(moves),'tool operation step')
        prior={i for row in moves[:step] for i in row['ids']}
        require(op['bolt'] in prior,'bolt missing at tool step')
        key='@driver'
        require(key not in parts,'duplicate driver')
        parts[key]=spec['envelope']
    else:
        key=spec['part']
        require(key in op['parts'],'unrelated withdrawal')
        prior=set(parts)-{key}
    # In either direction verify access to the exterior, not just the final pose.
    hits=sweep(parts,{key:points if inward else points[::-1]},sorted(prior),ctx['root'],inserting=True)
    return dict(kind=kind,member=key,checked=sorted(prior),hits=hits,
        status=max((x['status'] for x in hits),key=STATES.index,default='pass'))


def analyze(case,ctx):
    cfg=case['closure']['connections']
    links=key_by_id(case.get('assembly',{}).get('links',[]))
    rules=cfg.get('specs',{})
    require(set(rules)<=set(links),'unknown link')
    results={};rows=[]
    for k,op in links.items():
        kind=op['kind']
        if kind not in ('snap','thread','glue','adhesive'):continue
        ids=op['parts']
        info=results[k]=dict(kind=kind,parts=ids)
        status='unknown'
        msg='补充连接定义和实测依据。'
        if kind=='thread' and op.get('nut') and op.get('bolt'):
            try:info['geometry']=axial_geometry(op,ctx)
            except Exception as e:info['geometry_missing']=str(e)[:120]
        try:
            if kind in ('glue','adhesive'):
                require(op.get('exception') and op.get('surface'),'missing mechanical alternative review or bond faces')
                status='warning';msg='记录机械连接不可用原因，核实接合工艺和保持力。'
            else:
                spec=rules.get(k,{})
                params=dict(op,**spec)
                if kind=='thread':
                    msg='提供承压面至入口的夹层、有效牙长、底隙和头下长度区间。'
                    result=thread(params)
                    status='blocked' if result['issues']else 'pass'
                    if op.get('nut') and not info.get('geometry') and status=='pass':status='unknown'
                    if 'geometry'in info and result['engagement_min_mm']>info['geometry']['nominal_overlap_mm']+.02:
                        result['issues'].append('exceeds_geometry');status='blocked'
                    msg='按可行区间选长度，另核实批头、导牙和防松。'
                else:
                    msg='补充悬臂尺寸、层向许用应变、回弹、反向脱出和拆卸通道。'
                    result=snap(params)
                    proven=(result['within_model'] and 'recovered_overlap_mm' in result and
                            all(params.get(x)is True for x in ('springback_verified','release_access_verified',
                            'retention_verified','insertion_verified')) and bool(params.get('evidence_id')))
                    status='blocked' if result['issues'] else 'pass' if proven else 'unknown'
                info.update(result)
        except (KeyError,TypeError,ValueError) as e:info['missing']=str(e)
        for path in rules.get(k,{}).get('paths',[]):
            try:a=access(case,ctx,op,path)
            except Exception as e:a=dict(status='unknown',missing=str(e)[:140])
            info.setdefault('paths',[]).append(a)
            status=max(status,a['status'],key=STATES.index)
            if a['status']!='pass':msg='核对装入步骤的工具包络或解锁后的整段退出路径。'
        info['status']=status
        rows.append(item('retain',k,status,'connection.'+kind,
                '连接尺寸链或回弹依据不足。' if status=='unknown' else '核算连接的声明工况。',msg,parts=ids,
                issues=info.get('issues',[])))
    if not rows:rows.append(item('retain','@connections','unknown','connection.absent','未声明可校核的紧固或卡接。','说明实际保持方案。'))
    return dict(status=max((v['status']for v in rows),key=STATES.index),findings=rows,links=results)
