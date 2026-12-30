"""Manufacturing → mass/work → scoped SimpleCAE jobs → deformation envelopes.

Coordinates are CAD world mm. A nodal maximum is used only as a conservative
translation allowance under one selected static model. It is not a strength or
operational rating. No external programs run from analyze().
"""
import math
from pathlib import Path

from .common import STATES, digest, item, key_by_id, number, read, require, save, sha
from .geometry import step_shape, vec
from .cae_job import request


def _point(matrix,xyz):
    require(vec(xyz) and len(matrix)==4 and matrix[3]==[0,0,0,1]
            and all(len(r)==4 and all(map(number,r)) for r in matrix),'invalid transform')
    axes=[r[:3] for r in matrix[:3]]
    a,b,c=axes
    require(all(abs(math.hypot(*r)-1)<1e-7 for r in axes)
            and all(abs(a[i-2]*b[i-1]-a[i-1]*b[i-2]-c[i])<1e-7 for i in range(3)),
            'rigid right-handed transforms only')
    return [sum(t*v for t,v in zip(row,(*xyz,1))) for row in matrix[:3]]


def mass(part, cfg, root):
    """Return moments from freshly read STEP, explicit box or measured stock."""
    pid=part['id']
    props=cfg.get('mass',{}).get(pid,{})
    out={'source_sha256':part.get('sha256'), 'material':part.get('material')}
    if part.get('file'):
        require(sha(Path(root)/part['file'])==part['sha256'],'STEP hash differs')
    if 'mass_g' in props:
        require(number(props['mass_g']) and props['mass_g']>0 and props.get('source'),
                'measured mass, local centre and source required')
        return dict(out,mass_g=props['mass_g'],centroid_mm=_point(part['matrix_mm'],props['center_local_mm']),
                    model='declared',source=props['source'])
    density=props.get('density_g_cm3',cfg.get('density_g_cm3',{}).get(part.get('material')))
    fraction=props.get('solid_fraction',1.)
    require(number(density) and density>0,'missing material density')
    require(number(fraction) and 0<fraction<=1,'solid fraction in (0,1]')
    if part.get('file'):
        import build123d as bd
        solid=step_shape(part,root)
        require(len(solid.solids())==1,'supply separate single solids or measured mass')
        volume=solid.volume
        centre=list(solid.center(bd.CenterOf.MASS))
        geometry='STEP'
    else:
        require(part.get('geometry')=='box','need STEP or a declared solid world box')
        lo,hi=part['aabb_mm']
        require(vec(lo) and vec(hi) and all(x<y for x,y in zip(lo,hi)),'invalid world box')
        volume=math.prod(y-x for x,y in zip(lo,hi))
        centre=[(x+y)/2 for x,y in zip(lo,hi)]
        geometry='box'
    total=volume*density*fraction/1000
    require(number(total) and total>0 and vec(centre),'invalid mass or centroid')
    return dict(out,mass_g=total,volume_mm3=volume,centroid_mm=centre,model=geometry,
                density_g_cm3=density,solid_fraction=fraction,source=props.get('source','configured density assumption'))


def effort(motion, masses, cfg, joints=()):
    """Segment-mean generalized load by world work; q in mm or radians.

    Optionally evaluate at an actuator's own angle instead of the independent
    motion coordinate. Singular steps are unqualified, not a zero torque.
    """
    frames=motion['frames']
    controls=cfg.get('drives',{}).get(motion['id'],{})
    selector=controls.get('joint')
    unit=motion['unit']
    if selector:
        rel=[j for j in joints if j['id']==selector and j['motion']==motion['id']]
        require(len(rel)==1,'missing or ambiguous actuator joint')
        unit={'lever':'deg','slot_rocker':'deg','revolute':'deg','prismatic':'mm'}.get(rel[0]['type'])
    require(unit in ('deg','mm') and len(frames)>1,'input coordinate or samples')
    gravity=cfg.get('gravity_m_s2',[0,0,-9.80665])
    require(vec(gravity),'invalid gravity vector')
    factor=math.pi/180 if unit=='deg' else 1.
    ids=set(motion['parts'])
    require(ids and ids<=masses.keys(),'missing moving masses '+str(sorted(ids-masses.keys())))
    loads=[(p,masses[p]['centroid_mm'],[g*masses[p]['mass_g']/1000 for g in gravity]) for p in sorted(ids)]
    for f in controls.get('forces',[]):
        require(f['part'] in ids and vec(f['point_mm']) and vec(f['force_N']),'constant external force at a material point')
        loads.append((f['part'],f['point_mm'],f['force_N']))
    efficiency=controls.get('efficiency',1.)
    require(number(efficiency) and 0<efficiency<=1,'drive efficiency must be in (0,1]')
    units='Nmm' if unit=='deg' else 'N'
    require(set(controls)<=set(('joint','forces','efficiency','drag_'+units,'limit_'+units)),
            'unknown drive setting or mismatched units')
    drag=controls.get('drag_'+units,0.)
    require(number(drag) and drag>=0,'invalid drag')
    rating=controls.get('limit_'+units)
    require(rating is None or (number(rating) and rating>0),'invalid rating')
    def sample(f):
        q=f['values'][selector] if selector else f['q']
        require(number(q),'non-numeric driving coordinate')
        points=[_point(f['transforms'][p],x) for p,x,_ in loads]
        return q,points
    q0,p0=sample(frames[0])
    high=-1.
    maximum_span=0.
    for idx,f in enumerate(frames[1:],1):
        q,p=sample(f)
        dq=(q-q0)*factor
        require(abs(dq)>1e-12,'singular or stationary actuator interval')
        maximum_span=max(maximum_span,abs(dq))
        work=sum((x-y)*force for u,v,(_,_,forces) in zip(p0,p,loads) for x,y,force in zip(u,v,forces))
        demand=abs(work/dq)/efficiency+drag
        require(number(demand),'nonfinite generalized load')
        if demand>high:
            high=demand
            peak=dict(segment=idx,coordinate=[q0,q],work_Nmm=work,signed_ideal=work/dq)
        q0,p0=q,p
    return dict(unit=units,coordinate=selector or 'q',coordinate_unit=unit,segments=len(frames)-1,
                peak_interval=peak,peak_mean=high,largest_step_rad_or_mm=maximum_span,
                gravity_m_s2=gravity,efficiency=efficiency,drag=drag,parts=sorted(ids),
                moving_mass_g=math.fsum(masses[p]['mass_g'] for p in sorted(ids)),limit=rating,
                margin=None if rating is None else rating-high,
                scope='sampled segment means only; no inertial, preload, impact, safety or motor rating claim')


def evidence(req, ref, root):
    """Consume one solver review and independent source, selection and numerical checks."""
    require(ref['scope_sha256']==req['scope_sha256'],'stale geometry, process, placement or physical condition')
    docs={}
    for k in ['review','result','signal','interface']:
        path=Path(root)/ref[k]['file']
        require(sha(path)==ref[k]['sha256'],'modified '+k)
        docs[k]=read(path)
    r,raw,sig,region=(docs[k] for k in ('review','result','signal','interface'))
    src=req['inputs']['part']['sha256']
    require(r['execution']['state']=='completed' and r['result']['sha256']==ref['result']['sha256'],
            'solver did not complete or review does not match')
    require(raw['analysis']=='linear_static' and raw['source_model_sha256']==src==raw['source_step_sha256']
            ==region['model_sha256']==sha(req['step']),'wrong geometry or analysis')
    require(raw['source_case_sha256'] in r['inputs'].values() and
            {src,ref['interface']['sha256'],raw['source_case_sha256']}<=set(raw['source_files_sha256'].values()),
            'case / interface sources disagree')
    condition=req['inputs']['condition']
    require(condition['regions']=={k:v['rule']for k,v in region['regions'].items()} and
            all(v['faces'] for v in region['regions'].values()),'support or load selection drift')
    expected=condition['model']
    require(expected.get('loads') and expected.get('supports') and expected.get('material') and
            all(expected.get(k)==raw['case'].get(k) for k in ('material','mesh','conditions','probes','supports','loads','criteria')),
            'physical contract differs')
    scope=r['usage_feedback']['criterion_scope']
    require(scope['task_contract_sha256']==sig['task_contract_sha256']==digest(raw['task_contract'])
            and scope['selected_criteria']==['stiffness'] and sig==raw['evaluation_signal'],
            'selected criterion differs')
    verify=raw['assessment']['verification']
    comp=verify['mesh_comparisons']
    levels=raw['levels']
    require(len(levels)>=3 and len(comp)==len(levels)-1 and
            expected['mesh']['sizes_mm']==[r['mesh_size_mm']for r in levels],
            'insufficient or mismatched refinement')
    require(verify['force_and_moment_balance_passed'] and verify['small_response_screen_passed']
            and all(v['displacement_converged'] and all(p['converged'] for p in v.get('probes',{}).values())
                    for v in comp[-2:]),'equilibrium, displacement, probe or small response gate')
    value=levels[-1]['results']['max_displacement_mm']
    limit=expected['criteria'].get('max_displacement_mm')
    check=sig['criterion_assessments']['stiffness']
    require(number(value) and value>=0 and sig['metrics']['max_displacement_mm']==value and
            check['mesh_converged'] and check['equilibrium_passed'] and check['small_response_screen_passed'],
            'criterion and terminal result disagree')
    if limit is None:
        require(check['status'] in ('indeterminate','review_measurement') and
                scope['status'] in ('insufficient_evidence','review_measurement') and
                check.get('utilization') is None and raw['assessment']['allowable_displacement_mm'] is None,
                'inconsistent reading without acceptance threshold')
        state='unknown'  # Keep a numerical reading separate from any pass or comparison.
    else:
        require(number(limit) and limit>0 and scope['valid_for_selected_comparison'] and
                scope['status']==check['status'] and check['max_displacement_mm']==value
                and check['displacement_limit_mm']==limit,'criterion scope invalid')
        expected_status='pass_under_stated_model' if value<=limit else 'fail_under_stated_model'
        require(check['status']==expected_status,'threshold discrepancy')
        state='pass' if value<=limit else 'blocked'
    return dict(status=state,max_mm=value,limit_mm=limit,levels=len(levels),solver=raw['toolkit_version'],
                scope_sha256=req['scope_sha256'],criterion=check['status'],whole_model=raw['status'],
                reading_only=limit is None,selected_scope=scope['status'],
                task_contract_sha256=sig['task_contract_sha256'],result_sha256=ref['result']['sha256'],
                location_mm=levels[-1]['results']['max_displacement_location_mm'])

def analyze(case,ctx):
    """No solver is launched. Emit explicit scoped requests for changed or missing cases."""
    rows,parts=[],ctx['parts']
    masses,efforts,checks,deformation,tasks,changed={},{},{},{},[],{}
    prev=(ctx.get('previous') or {}).get('codesign',{}).get('coupling',{})
    def add(code,key,ids,state,detail,action):
        rows.append(item('operate',key,state,code,detail,action,parts=sorted(ids)))
    def result():
        return dict(schema='simplecam.coupling/1',status=max((x['status'] for x in rows),key=STATES.index,
                    default='unknown'),findings=rows,masses=masses,drives=efforts,checks=checks,
                    requests=tasks,deformation_mm=deformation,changed=changed,physical_release=False)
    try:
        cfg=case['codesign']['coupling']
        specs=key_by_id(cfg.get('checks',[]))
        motions=key_by_id((ctx.get('kinematics') or {}).get('motions',[]))
        require(isinstance(cfg.get('drives',{}),dict) and isinstance(cfg.get('mass',{}),dict),
                'mass and drives must be mappings')
        needed={p for p in parts if not parts[p].get('stock') and not parts[p].get('display_only')}
        needed.update(cfg.get('mass',{}))
        for m in motions.values():
            needed.update(m['parts'])
        require(needed<=parts.keys() and all(c['part'] in parts for c in specs.values()),'unknown part')
    except (ValueError,TypeError,AttributeError,KeyError) as e:
        add('cae.config','@coupling',[],'unknown',str(e),'补齐质量、载荷或刚度任务输入。')
        return result()
    for pid in sorted(needed):
        try:
            m=mass(parts[pid],cfg,ctx['root'])
            masses[pid]=m
            prior=prev.get('masses',{}).get(pid)
            if prior and prior!=m:
                changed.setdefault('mass_g',{})[pid]=m['mass_g']-prior['mass_g']
        except Exception as exc:
            add('cae.mass',pid,[pid],'unknown',str(exc)[:200],'提供当前实体、材料等效密度或可追溯实测质量与重心。')
    if masses:
        total=sum(x['mass_g'] for x in masses.values())
        centroid=[sum(x['mass_g']*x['centroid_mm'][i] for x in masses.values())/total for i in range(3)]
        add('cae.mass_summary','@mass',masses,'warning' if any(x['model']!='declared' for x in masses.values()) else 'pass',
            f'{len(masses)} 个计入件的质量约 {total:.4f} g，重心 {[round(x,4) for x in centroid]} mm。',
            '仅含纳入清单的零件，实测打印件及安装件质量、重心后重新核算。')
    if not motions or set(cfg.get('drives',{}))-motions.keys():
        add('cae.drive_coverage','@drives',[],'unknown','缺失运动序列。','提供驱动坐标和各移动件的姿态。')
    for key,motion in motions.items():
        try:
            e=effort(motion,masses,cfg,ctx['kinematics'].get('joints',[]))
            efforts[key]=e
            state='unknown' if e['margin'] is None else 'blocked' if e['margin']<0 else 'warning'
            limit='未提供' if e['limit'] is None else str(e['limit'])
            add('cae.effort',key,e['parts'],state,
                f"{e['coordinate']} 广义力的区间均值峰值 {e['peak_mean']:.6g} {e['unit']}，限值{limit}。",
                '核对驱动坐标和额定能力，实测摩擦、冲击和加速度。超出限值时减重或调整传动。')
            old=prev.get('drives',{}).get(key)
            if old and old!=e:
                changed.setdefault('drive',{})[key]=dict(previous=old['peak_mean'],current=e['peak_mean'],unit=e['unit'])
        except Exception as exc:
            add('cae.effort',key,motion['parts'],'unknown',str(exc)[:180],'补全移动质量与重心，检查输入坐标奇异性和加载位置。')
    if not specs:
        add('cae.coverage','@checks',[],'unknown','未指定结构检查。','定义当前 STEP 受力面、支承、材料假设与位移限值。')
    for key in sorted(set(prev.get('checks',{}))-specs.keys()):
        add('cae.removed',key,[i for i in [prev['checks'][key].get('part')] if i in parts],
            'unknown','旧版检查未映射到新构型。','交代原任务替代关系，重新绑定约束和载荷。')
    absent=set()
    for key,spec in specs.items():
        pid=spec['part']
        entry=checks[key]=dict(part=pid,status='unknown')
        req=None
        try:
            req=request(parts[pid],case,spec,ctx['root'])
            entry['scope_sha256']=req['scope_sha256']
            before=prev.get('checks',{}).get(key,{})
            if before and before.get('scope_sha256')!=req['scope_sha256']:
                changed.setdefault('reanalysis',[]).append(key)
                if before.get('result_sha256')==spec.get('evidence',{}).get('result',{}).get('sha256') and before.get('result_sha256'):
                    raise ValueError('changed analysis scope with same prior solver output')
            require(spec.get('evidence'),'no current SimpleCAE review')
            g=evidence(req,spec['evidence'],ctx['root'])
            entry.update(g)
            deformation[pid]=max(deformation.get(pid,0.),g['max_mm'])
            criteria='无验收限值，仅记录位移' if g['limit_mm'] is None else f"限值 {g['limit_mm']} mm，{g['criterion']}"
            add('cae.stiffness',key,[pid],g['status'],
                f"{g['levels']} 级网格，位移 {g['max_mm']:.6g} mm，{criteria}。",
                '将变形回写全行程检查，只对声明的线性静力工况有效。')
        except Exception as exc:
            absent.add(pid)
            msg=str(exc)[:240]
            entry['reason']=msg
            add('cae.reanalysis',key,[pid],'unknown',msg,'重绑位姿、材料和工况，复核选面，再执行 SimpleCAE。')
            if req is not None:
                row=dict(id=key,part=pid,scope_sha256=req['scope_sha256'],reason=msg,
                         stage='prepare' if req['inputs']['condition'] else 'define_conditions')
                if ctx.get('out') is not None:
                    filename='cae/'+digest([key,req['scope_sha256']])+'.request.json'
                    save(Path(ctx['out'])/filename,req)
                    row.update(file=filename,sha256=sha(Path(ctx['out'])/filename))
                else:
                    row['request']=req
                tasks.append(row)
    # Don't pass a partial envelope when any required load case on this part is unqualified.
    for pid in absent:
        deformation.pop(pid,None)
    return result()
