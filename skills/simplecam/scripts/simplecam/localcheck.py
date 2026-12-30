"""Bounded STEP chord sampling in print coordinates. No toolpath or support generation."""
import math
from .common import STATES, item, key_by_id, number, require
from .geometry import step_shape
from .print_features import bridges, critical_section, footprint, probe_tool, scan_features
from .regions import coverage,regions


def inspect(part, root, profile, n, cfg=None, features=()):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    from OCP.IntCurveSurface import IntCurveSurface_In, IntCurveSurface_Out
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
    from OCP.gp import gp_Pnt, gp_Dir, gp_Lin, gp_Vec
    from OCP.TopTools import TopTools_IndexedMapOfShape

    cfg=cfg or {}
    h, wall, floor = (profile[k] for k in ('layer_mm','wall_screen_mm','floor_screen_mm'))
    require(profile['process']=='fdm' and all(number(x) and x>0 for x in (h,wall,floor)), 'FDM screening profile')
    matrix = [list(r)+[0] for r in part['rotation']]+[[0,0,0,1]]
    model = step_shape(dict(part,matrix_mm=matrix),root)
    require(len(model.solids())==1, 'one closed solid per check')
    bb = model.bounding_box()
    lo, size = list(bb.min), list(bb.size)
    reach = math.hypot(*size)+2
    ray = IntCurvesFace_ShapeIntersector()
    ray.Load(model.wrapped,1e-7)
    face_ids=TopTools_IndexedMapOfShape()
    for f in model.solids()[0].faces():face_ids.Add(f.wrapped)

    def shoot(start, direction):
        ray.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*direction)), 0., reach)
        require(ray.IsDone(), 'incomplete STEP ray')
        return ray.NbPnt()

    def normal(i):
        u,v = gp_Vec(), gp_Vec()
        BRepAdaptor_Surface(ray.Face(i)).D1(ray.UParameter(i),ray.VParameter(i),gp_Pnt(),u,v)
        return u.Crossed(v).Normalized()

    result = dict(id=part['id'],sha256=part['sha256'],rotation=part['rotation'],bounds_mm=[lo,list(bb.max)],
                  rays=3*n*n,ambiguous=0,missed_intervals=0,grid_pitch_mm=[v/n for v in size],
                  bed_z_mm=lo[2],layer_mm=h,inner_shells=len(model.solids()[0].shells())-1)
    def hit(point,direction,transition):
        count=shoot(point,direction)
        if (not count or ray.Transition(1)!=transition or ray.WParameter(1)<=1e-6 or
                (count>1 and ray.WParameter(2)-ray.WParameter(1)<=1e-6)):
            return None
        land=(ray.WParameter(2)-ray.WParameter(1) if count>1 and
              transition==IntCurveSurface_In and ray.Transition(2)==IntCurveSurface_Out else None)
        ordinal=face_ids.FindIndex(ray.Face(1))-1
        if ordinal<0:return None
        return dict(point_mm=ray.Pnt(1).Coord(),distance_mm=ray.WParameter(1),land_mm=land,face=ordinal,
                    normal=normal(1).Coord())

    classifier=None
    def trace(point,direction):
        """All transitions plus independent solid membership at the declared centre."""
        nonlocal classifier
        if classifier is None:classifier=BRepClass3d_SolidClassifier(model.solids()[0].wrapped)
        classifier.Perform(gp_Pnt(*point),1.e-7)
        material={TopAbs_IN:True,TopAbs_OUT:False}.get(classifier.State())
        transitions={IntCurveSurface_In:'in',IntCurveSurface_Out:'out'}
        return material,[(ray.WParameter(k),transitions.get(ray.Transition(k)),
                          face_ids.FindIndex(ray.Face(k))-1) for k in range(1,shoot(point,direction)+1)]

    result['footprint']=footprint(model,lo[2],cfg)
    result['regions']=regions(part,features,hit,trace)
    if cfg.get('feature_scan'):result['features']=scan_features(model,lo[2],cfg)
    result['sections']=[]
    sections=cfg.get('critical_sections',{}).get(part['id'],[])
    require(len(sections)<=128,'critical section budget')
    for section in key_by_id(sections).values():
        record=dict(id=section['id'],source=section)
        try:record.update(critical_section(section,part['rotation'],hit))
        except Exception as e:record.update(status='unknown',reason=str(e)[:140])
        result['sections'].append(record)
    starts, flats, layers = [], [], {}
    for axis,name in enumerate(('X','Y','Z')):
        limit = floor if axis==2 else wall
        stats = result[name] = dict(samples=0,thin=0,screen_mm=limit,oblique=0,nonparallel=0)
        a,b = [k for k in range(3) if k!=axis]
        for i in range(n):
            for j in range(n):
                p = lo.copy()
                p[axis] -= 1
                p[a] += (i+.47)*size[a]/n
                p[b] += (j+.53)*size[b]/n
                count = shoot(p, [int(k==axis) for k in range(3)])
                # Reject tangent / coincident / inconsistent boundary crossings.
                if count%2 or any(ray.Transition(k)!=(IntCurveSurface_In if k%2 else IntCurveSurface_Out)
                                  or (k>1 and ray.WParameter(k)-ray.WParameter(k-1)<=1e-6)
                                  for k in range(1,count+1)):
                    result['ambiguous'] += 1
                    continue
                previous = 0.
                for k in range(1,count+1,2):
                    begin,end = ray.WParameter(k)-1, ray.WParameter(k+1)-1
                    na,nb = normal(k),normal(k+1)
                    if min(abs(na.Coord()[axis]),abs(nb.Coord()[axis]))>.8 and abs(na.Dot(nb))>.96:
                        stats['samples'] += 1
                        stats['thin'] += int(end-begin<limit-1e-6)
                        if end-begin<stats.get('minimum_mm',math.inf):
                            stats.update(minimum_mm=end-begin, span_mm=[ray.Pnt(m).Coord() for m in (k,k+1)])
                    elif min(abs(na.Coord()[axis]),abs(nb.Coord()[axis]))<=.8:
                        stats['oblique']+=1
                    else:stats['nonparallel']+=1
                    if axis==2:
                        # Store only occupied intervals of layer centers, never allocate a full voxel grid.
                        first,last = math.ceil(begin/h-.5),math.floor(end/h-.5)
                        if last>=first>=0:
                            col = layers.setdefault((i,j),[])
                            if first and (not col or col[-1][1]<first-1):
                                starts.append((i,j,first,lo[2]+begin,lo[2]+previous,p[:2]))
                                if abs(na.Z())>.999999:flats.append(starts[-1])
                            col.append((first,last))
                        else:
                            result['missed_intervals'] += 1
                        previous = end
    # Independently confirm a sampled chord before treating it as a thickness.
    # Keep such screens distinct from owner-specified load-bearing sections.
    if cfg.get('feature_scan') or features:
        for i,name in enumerate('XYZ'):
            probe=result[name]
            if 'span_mm' not in probe:continue
            ends=probe['span_mm']
            section=dict(point_mm=[(a+b)/2 for a,b in zip(*ends)],
                         direction=[int(j==i)for j in range(3)],minimum_mm=probe['screen_mm'])
            normal_check=critical_section(section,[[1,0,0],[0,1,0],[0,0,1]],hit)
            probe['normal_check']=normal_check
        result['normal_coverage']=coverage(result,hit)
    isolated = [s for s in starts if not any(x<=s[2]-1<=y
                for i in range(s[0]-1,s[0]+2) for j in range(s[1]-1,s[1]+2)
                for x,y in layers.get((i,j),()))]
    result['bridges']=bridges(flats,lo[2],h,hit,cfg.get('anchor_mm',0),cfg.get('bridge_max_mm'))
    probes = []
    # Sample the air gap below starts. A line with no hit gives no finite tool clearance.
    candidates = isolated or starts
    for t in range(min(len(candidates),16)):
        i,j,layer,z,prev,xy = candidates[t*len(candidates)//min(len(candidates),16)]
        point = xy+[(z+prev)/2]
        clear = [sign+axis for k,axis in enumerate('XYZ') for sign,d in (('+',1),('-',-1))
                 if not shoot(point,[d if m==k else 0 for m in range(3)])]
        probes.append(dict(layer=layer+1, surface_mm=xy+[z], void_mm=point, open_rays=clear))
        if 'tool_diameter_mm' in cfg:
            probes[-1]['tool']=probe_tool(model,probes[-1],cfg['tool_diameter_mm'],reach)
    result.update(occupied_columns=len(layers),raised_starts=len(starts),isolated_starts=len(isolated),
                  probes=probes,occluded=sum(not p['open_rays'] for p in probes))
    return result


def analyze(case,ctx):
    config = dict(case['closure']['localcheck'])
    options=case.get('rulebook',{})
    if 'tool_diameter_mm'in options:
        config['tool_diameter_mm']=max(options['tool_diameter_mm'],config.get('tool_diameter_mm',0))
    if options.get('sections'):
        sections={k:list(v) for k,v in config.get('critical_sections',{}).items()}
        for k,v in options['sections'].items():sections.setdefault(k,[]).extend(v)
        config['critical_sections']=sections
    ids,n = config['parts'],config.get('grid',16)
    require(isinstance(ids,list) and ids and len(set(ids))==len(ids),'unique part IDs')
    require(type(n) is int and 4<=n<=48,'grid 4..48')
    require(set(config.get('critical_sections',{}))<=set(ids),'unknown critical section part')
    require(type(config.get('direct_bed',False))is bool,'direct_bed must be boolean')
    require(type(config.get('feature_scan',False)) is bool,'feature_scan must be boolean')
    optional=('max_pin_ratio','min_bore_mm','min_pin_mm','first_layer_growth_mm')
    require(config.get('feature_scan') or not set(optional)&config.keys(),'feature limits require feature_scan')
    for key in ('bridge_max_mm','anchor_mm','min_tip_margin_mm','min_bed_mm2','tool_diameter_mm',*optional):
        if key in config:require(number(config[key]) and config[key]>0,key+' must be positive')
    parts,findings = [],[]
    by_part={}
    for op in case.get('fits',[]):
        if op.get('model')!='pair':continue
        for f in op.get('features',[]):
            if f.get('part') in op.get('parts',[]):by_part.setdefault(f['part'],[]).append((op,f))
    for pid in ids:
        def report(status,code,detail,action):
            findings.append(item('make',pid,status,'dfm.local.'+code,detail,action,parts=[pid]))
        try:
            features=by_part.get(pid,[])
            require(len(features)<=256,'fit region budget')
            r = inspect(ctx['parts'][pid],ctx['root'],ctx['profile'],n,config,features)
        except Exception as exc:
            report('unknown','input',str(exc)[:200],'核对 STEP 版本、打印方向和工艺参数。')
            continue
        parts.append(r)
        for region in r['regions']:
            if region['status']=='pass':
                findings.append(item('make',pid,'pass','dfm.local.region',
                    '接口 '+'、'.join(region['fit_ids'])+'，仅定位声明方向的采样跨度。',
                    '异形轮廓、传力或整孔一致性仍需配对与实测。',
                    parts=[pid],issue_id='/'.join(region['fit_ids'])))
            elif region['status']=='unknown':
                findings.append(item('make',pid,'unknown','dfm.local.region',
                    '接口 '+'、'.join(region['fit_ids'])+'，'+region['reason']+'。',
                    '核对原生特征、异形截面与配对件。局部射线只确认采样位置。',
                    parts=[pid],issue_id='/'.join(region['fit_ids'])))
        bed=r['footprint']
        report(bed['status'],'footprint',f"名义贴床面积 {bed['area_mm2']:.3f} mm²，{bed['reason']}。",
               '核对首层、倾覆裕量、筏层和实际附着。')
        if 'features' in r:
            a=r['features']
            missing_limits=[name for name,features in [('min_bore_mm',a['bores']),
                ('min_pin_mm',a['pins']),('max_pin_ratio',a['pins'])] if features and name not in config]
            a['missing_limits']=missing_limits
            pending=a['partial_cylinder_faces'] or missing_limits
            report('warning' if a['flagged_cylinders'] else 'unknown' if pending else 'pass',
                   'cylinders',f"水平内圆柱 {a['horizontal_bores']}，实心凸柱候选 {len(a['pins'])}，未归类局部圆柱面 {a['partial_cylinder_faces']}。",
                   '检查孔顶悬垂、最小孔径、凸柱长径比及根部，截断面另查。'+
                   ('缺少局部阈值 '+', '.join(missing_limits) if missing_limits else ''))
            report('warning' if a['square_edge_count'] else 'pass','bed_edge',
                   f"首层直角接边总长 {a['square_edge_mm']:.3f} mm。",
                   '若是配合面，实测首层胀脚和补偿。只在允许的非功能区考虑倒角。')
        for x in r['sections']:
            findings.append(item('make',pid,x['status'],'dfm.local.section',
                f"指定截面 {x['id']}，实测厚度 {x.get('thickness_mm','待核')} mm。",
                '复核局部内点、法向和功能尺寸下限。',parts=[pid],issue_id=x['id']))
        b=r['bridges']
        if b['flat_starts']:
            report('warning' if b['over_limit'] else 'unknown' if b['limit_mm'] is None or
                   b['untested'] or b['without_proven_lands'] or not b['anchor_min_mm'] else 'pass',
                   'bridge',f"水平起始点抽查 {b['tested']} 处，双侧有锚点 {b['with_two_lands']} 处。",
                   '核对切片走向、两侧锚固、材料试桥跨距和支撑取出空间。')
        thin = sum(r[k]['thin'] for k in 'XYZ')
        missing = [k for k in 'XYZ' if not r[k]['samples']]
        normals=r.get('normal_coverage',{})
        incomplete=normals.get('unresolved',0)
        report('warning' if thin or normals.get('below_screen') else 'unknown' if missing or incomplete else 'pass','thickness',
               f"低于筛查值的局部弦长 {thin} 处，缺测轴 {','.join(missing) or '无'}。"+
               (f"法向加密确认 {normals['refined']} 轴，待核 {incomplete} 轴，法向偏薄 {normals['below_screen']} 轴。" if normals else ''),
               '按 span_mm 复核局部壁厚或底厚。抽样不能证明全局最小厚度。')
        incomplete = not r['occupied_columns'] or r['ambiguous'] or r['missed_intervals']
        report('unknown' if incomplete else
               'warning' if r['raised_starts'] else 'pass','layers',
               f"悬空起始采样点 {r['raised_starts']}，其中前层邻域无命中 {r['isolated_starts']}，"
               f"歧义射线 {r['ambiguous']}，层中心漏采区间 {r['missed_intervals']}。",
               '检查首层、桥接和支撑切片。采样空隙可能遗漏窄特征。')
        report('unknown' if r['raised_starts'] or r['inner_shells'] or incomplete else 'pass',
               'removal',f"内壳 {r['inner_shells']}，六向直线均受阻 {r['occluded']}/{len(r['probes'])}。",
               '核对实际支撑及取出路径。空腔不必然有支撑，点射线不代表工具可达。')
    return dict(status=max((f['status'] for f in findings),key=STATES.index),findings=findings,parts=parts,
                summary=dict(requested=len(ids),checked=len(parts),grid=n,scope='sampled_STEP_print_pose',
                             **{k:sum(p[k] for p in parts) for k in ('raised_starts','isolated_starts','inner_shells','occluded')},
                             thin=sum(p[k]['thin'] for p in parts for k in 'XYZ'),
                             two_land_samples=sum(p['bridges']['with_two_lands']for p in parts),
                             bed_review=sum(p['footprint']['status']!='pass' for p in parts),
                             sections=sum(len(p['sections'])for p in parts),
                             regions=sum(len(p['regions']) for p in parts),
                             region_pending=sum(v['status']=='unknown' for p in parts for v in p['regions']),
                             normal_initial_unresolved=sum(p.get('normal_coverage',{}).get('initial_unresolved',0)for p in parts),
                             normal_refined=sum(p.get('normal_coverage',{}).get('refined',0)for p in parts),
                             normal_unresolved=sum(p.get('normal_coverage',{}).get('unresolved',0)for p in parts),
                             feature_scans=sum('features'in p for p in parts),
                             horizontal_bores=sum(p.get('features',{}).get('horizontal_bores',0)for p in parts),
                             pin_candidates=sum(len(p.get('features',{}).get('pins',[]))for p in parts),
                             square_edges=sum(p.get('features',{}).get('square_edge_count',0)for p in parts),
                             tool_checked=sum('tool' in q for p in parts for q in p['probes']),
                             tool_no_exit=sum('tool' in q and not q['tool']['clear']for p in parts for q in p['probes'])))
