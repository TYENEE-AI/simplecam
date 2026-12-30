"""Check a declared assembly recipe, connections and post-assembly motion."""
from collections import Counter
from graphlib import CycleError, TopologicalSorter

from .common import digest, item, key_by_id, number, require
from .geometry import ZERO, sweep, vec


def layout_digest(parts):
    return digest(sorted([p['id'],p['sha256'],p['matrix_mm']] for p in parts))


def report_digest(evidence):
    return digest({k:v for k,v in evidence.items() if k!='report_sha256'})


def sequence(moves, parts):
    """Flatten bench operations with their own installed set. Preserve the main step number."""
    require(Counter(i for m in moves for i in m['ids'])==Counter(parts.keys()), '主安装动作漏件或重复')
    placed = []
    for n,m in enumerate(moves,1):
        bench = []
        prep = m.get('prep',[])
        if prep:
            require(Counter(i for q in prep for i in q['ids'])==Counter(m['ids']), '预装组漏件或重复')
        for k,op in enumerate([*prep,m],1):
            main = k>len(prep)
            require(main or not op.get('prep'), '仅支持一层工作台预装')
            prior = placed if main else bench
            ids, method = op['ids'], op['method']
            require(ids and method in ('base','rigid','thread','snap','stock'), '缺少装入方法')
            require(method!='base' or (not prior and len(ids)==1), '仅允许首件作为基准')
            ways = op['waypoints_mm']
            require(set(ways)==set(ids), '路径与动作成员不一致')
            for i,w in ways.items():
                require(len(w)>=2 and all(map(vec,w)) and tuple(w[-1])==ZERO, f'{i} 缺安装终点')
                require(method=='base' or any(w[0]), f'{i} 缺装入行程')
                if 'offsets_mm' in op:
                    require(w[0]==op['offsets_mm'][i], f'{i} 起点不一致')
            yield n, None if main else k, op, prior.copy()
            prior.extend(ids)


def verify_report(e, parts, moves, steps):
    require(e['report_sha256']==report_digest(e), '路径报告已变更')
    require(e['moves']==moves and e['layout_sha256']==layout_digest(parts.values()), '布局或动作已变更')
    require(e['sha256']=={i:p['sha256'] for i,p in parts.items()}, '模型版本已变更')
    require(e['checks']>0 and len(e['group_checks'])==len(steps), '缺路径覆盖记录')
    for (n,k,op,prior),g in zip(steps,e['group_checks']):
        count = len(op['ids'])
        require((g['step'],g['fixture_step'],g['installed'],g['moving'])==(n,k,len(prior),count),
                f'{n} 动作集不匹配')
        require(g['rigid_equal_velocity_pairs']+g['opposed_velocity_sweeps']==count*(count-1)//2,
                f'{n} 并行动作缺检')
        require((op['method']=='stock')==g['untested_internal_stock_assembly'], '供货总成声明不符')
    for c in e['contacts']:
        if c['kind']=='outside_finite_segment':
            require(c['inner_contact_mm']>c['travel_mm'], '疑似进入接触段')
            continue
        v = c['brep_spot_checks']['common_mm3']
        require(v and all(number(x) and x>=0 for x in v), '接触抽检缺失')
        if c['kind']=='nominal_thread':
            require(abs(v[0]-c['static_mm3'])<=.0001 and all(b<=a+.0001 for a,b in zip(v,v[1:])),
                    '螺纹接触不符')
        else:
            require(c['kind']=='nominal_seat_zero_overlap_at_samples' and max(v)<=.00001, '存在未解释接触')
    return e['issues']


def trace(q, target, paths, prior, ctx, subassembly=False):
    try:
        hits = sweep(ctx['parts'],paths,prior,ctx['root'],ctx['geometry_cache'],
                     inserting=q=='insert',subassembly=subassembly)
    except Exception as exc:  # Optional CAD runtime or unreadable solids are never clear paths.
        yield item(q,target,'unknown','path.geometry',str(exc),'提供装配坐标包络或有效 STEP 与变换。',parts=list(paths))
        return
    for h in hits:
        if h['segment']==0:
            yield item(q,target,'unknown','path.approach','轨迹起点仍在已装区域包络内。',
                       '补充从外部进入的路径。',parts=h['parts'])
            continue
        problem = '实体侵入' if h['status']=='blocked' else '包络重叠待精核'
        yield item(q,target,h['status'],'path.collision',f"{h['parts']} 第 {h['segment']} 段{problem}。",
                   '调整路线、顺序或避让结构，复核相邻件。',parts=h['parts'],moving=list(paths),contact=h)
    if not hits:
        yield item(q,target,'pass','path.sweep','给定平移段未检出侵入。','核对公差与实际操作空间。',
                   parts=list(paths),checked=[*paths,*prior])


def insertion(a,ctx):
    parts, moves, proof = ctx['parts'], a.get('moves',[]), a.get('evidence')
    require(moves, '缺装配步骤')
    steps = list(sequence(moves,parts))
    topo = TopologicalSorter({n:[] for n in range(1,len(moves)+1)})
    for u,v in a.get('precedes',[]):
        require(1<=u<=len(moves) and 1<=v<=len(moves), '先后约束索引越界')
        topo.add(v,u)
    try:
        order = list(topo.static_order())
    except CycleError:
        yield item('insert','@order','blocked','order.cycle','先后依赖成环。','改变分件、路径或连接。')
    else:
        if any(u>=v for u,v in a.get('precedes',[])):
            yield item('insert','@order','blocked','order.precedence','顺序违反前置关系。','按建议次序重排并重算。',suggestion=order)
        else:
            yield item('insert','@order','pass','order.coverage',f'{len(moves)} 次放置，共 {len(steps)} 个动作。','按当前次序复查。')
    if proof is not None:
        issues = verify_report(proof,parts,moves,steps)
        yield item('insert','@paths','blocked' if issues else 'pass','path.report',
                   f"外部路径报告有 {len(issues)} 项冲突。",'按当前模型复核冲突和假定接触。',issues=issues)
    for n,k,op,prior in steps:
        ids, method = op['ids'], op['method']
        target = f'@step.{n}' + (f'.{k}' if k else '')
        supplied = (method=='stock' and all(parts[i]['stock'] for i in ids)
                    and set(ids) in map(set,a.get('supplied',[])))
        if method=='stock' and not supplied:
            yield item('insert',target,'unknown','supply.unverified','组内装入依赖已备妥的总成。',
                       '核实整组供货或补充拆件装配证据。',parts=ids)
        if method=='snap':
            held = {r['id'] for r in (proof or {}).get('compliant_insertion',[]) if r.get('held_sha256') and r['step']==n}
            flexible = set(ids) & set(a.get('snap_parts',ids))
            if not flexible or not flexible<=held:
                yield item('insert',target,'unknown','snap.path','缺少压缩状态路径。','校核卡扣压入和回弹。',parts=ids)
        if proof is None and method!='base':
            if op.get('loose_offsets_mm') or op.get('loose_offset_mm') or method=='snap':
                yield item('insert',target,'unknown','path.special','装入包含柔性或松置状态。','提供分状态轨迹检查。',parts=ids)
            else:
                yield from trace('insert',target,op['waypoints_mm'],prior,ctx,supplied or bool(op.get('prep')))
    bolts = [i for _,_,op,_ in steps if op['method']=='thread' for i in op['ids']]
    demand = ({l['bolt'] for l in a.get('links',[]) if l.get('bolt')} |
              {i for i,p in parts.items() if p.get('requires_tool')} | set(a.get('tools',{})))
    if demand-set(bolts):
        yield item('insert','@tools','unknown','tool.missing_step','紧固件缺少锁紧步骤。','补充工具动作。',parts=sorted(demand-set(bolts)))
    if proof is not None:
        groups = proof['group_checks']
        check_ids = Counter(proof['driver_checks'])==Counter(bolts)
        check_steps = all(Counter(g['tool_envelopes'])==Counter(op['ids'] if op['method']=='thread' else [])
                          for (_,_,op,_),g in zip(steps,groups))
        if not check_ids or not check_steps:
            yield item('insert','@tools','unknown','tool.coverage','批头包络证据未逐步覆盖紧固清单。','补做工具扫掠。',parts=bolts)
    for bolt in bolts:
        tool = a.get('tools',{}).get(bolt,{})
        d,w = tool.get('diameter_mm'),tool.get('access_mm')
        status = 'unknown'
        if number(d) and d>0:
            if number(w):
                status = 'blocked' if d>=w else 'pass'
            if proof is not None and status!='blocked':
                status = 'pass' if check_ids and check_steps and proof['driver_diameter_mm'].get(bolt)==d else 'unknown'
        text = f'批头直径 {d} mm。' if number(d) else '缺批头直径。'
        if number(w):
            text += f'通道最小直径 {w} mm。'
        elif proof is not None:
            text += '按原包络核对。'
        yield item('insert',bolt,status,'tool.access',text,
                   '复核全程工具包络、手柄和操作空间。',parts=[bolt])


def retention(a,ctx):
    links = key_by_id(a.get('links',[]))
    parts = ctx['parts']
    graph = {i:{i} for i,r in parts.items() if not r.get('display_only')}
    covered = set()
    def join(ids):
        members = set(ids) & graph.keys()
        for i in members:
            graph[i].update(members)
    for ids in a.get('supplied',[]):
        if all(parts[i]['stock'] for i in ids):
            join(ids)
    for name,r in links.items():
        ids,kind = r['parts'],r['kind']
        require(ids and set(ids)<=parts.keys() and all(not r.get(k) or r[k] in ids for k in ('bolt','nut')), '连接成员错误')
        covered.update(ids)
        if kind!='none':
            join(ids)
        length,minimum = r.get('engagement_mm'),r.get('min_engagement_mm')
        state,detail = 'unknown', r.get('retention') or '缺少定量保持依据。'
        if kind=='adhesive':
            state = 'warning' if r.get('exception') and r.get('surface') else 'blocked'
            detail = '胶接须记录例外理由、作用面和试验要求。'
        elif kind=='none' or (number(length) and (length<=0 or (number(minimum) and length<minimum))):
            state,detail = 'blocked',f'未可靠止退，咬合 {length} mm，要求 {minimum} mm。'
        elif kind in ('seat','snap','thread') and len(set(ids))>=2 and number(length) and number(minimum) and minimum>0:
            if kind!='thread' or r.get('bolt'):
                state,detail = 'pass',f'名义咬合 {length} mm，要求 {minimum} mm。'
        if kind=='snap' and state!='blocked':
            need,limit = r.get('deflection_mm'),r.get('allowable_mm')
            if number(need) and number(limit) and need>limit:
                state,detail = 'blocked','压入变形超过允许值。'
            elif not (number(need) and need>0 and number(limit) and r.get('springback_verified') is True):
                state,detail = 'unknown','缺少卡扣变形限值或回弹依据。'
        yield item('retain',name,state,'joint.'+kind,detail,'核对有效咬合、止退和拆装后的保持力。',parts=ids)
    missing = [i for i,p in parts.items() if not p['stock'] and not p.get('display_only') and i not in covered]
    if missing or not links:
        yield item('retain','@links','unknown','joint.coverage','连接依据不完整。','为每件功能件指定连接和止退。',parts=missing)
    groups, unseen = [], set(graph)
    while unseen:
        todo = [min(unseen)]
        group = set()
        while todo:
            i = todo.pop()
            if i not in group:
                group.add(i)
                todo.extend(graph[i]-group)
        groups.append(sorted(group))
        unseen -= group
    if len(groups)>1:
        yield item('retain','@links','unknown','joint.disconnected',f'功能件连接图分成 {len(groups)} 组。',
                   '补充组间连接或已核对的供货关系。',groups=groups)


def operation(a,ctx):
    parts = ctx['parts']
    motions = key_by_id(a.get('motions',[]))
    if not motions or set(a.get('required_motions',[]))-motions.keys():
        yield item('operate','@motions','unknown','motion.coverage','缺少要求的功能检查。','提供工况与使用动作。')
    for name,r in motions.items():
        paths = r.get('waypoints_mm')
        ids = r.get('parts',list(paths or {}))
        require(set(ids)<=parts.keys(), '运动成员错误')
        if paths:
            require(set(paths)==set(ids) and all(len(v)>=2 and all(map(vec,v)) and tuple(v[0])==ZERO
                    and any(any(w) for w in v) for v in paths.values()), '缺运动起点或行程')
            yield from trace('operate',name,paths,sorted(parts.keys()-set(ids)),ctx)
        else:
            samples, conflicts = r.get('samples'), r.get('conflicts')
            if isinstance(conflicts,list):
                conflicts = len(conflicts)
            valid = (type(samples)==int and samples>=2 and type(conflicts)==int and conflicts>=0
                     and r.get('layout_sha256')==layout_digest(parts.values()))
            status = 'unknown' if not valid else 'blocked' if conflicts else 'warning'
            yield item('operate',name,status,'motion.sampled',f'外部离散姿态 {samples} 个，冲突 {conflicts} 个。',
                       '核对未采样姿态、受载与实装。',parts=ids)
        if 'required_range' in r:
            req,got = r['required_range'],r.get('actual_range')
            require(len(req)==2 and all(map(number,req)) and req[0]<req[1], '无效行程')
            if paths:
                axis = r.get('axis')
                got = None
                if axis in ('X','Y','Z'):
                    values = [point['XYZ'.index(axis)] for point in paths[ids[0]]]
                    got = [min(values), max(values)]
            if got:
                require(len(got)==2 and all(map(number,got)) and got[0]<=got[1], '无效覆盖范围')
            state = 'unknown' if not got else 'pass' if got[0]<=req[0] and got[1]>=req[1] else 'blocked'
            yield item('operate',name,state,'motion.range',f'要求 {req}，覆盖 {got}。','核对行程与限位。',parts=ids)
        if 'clearance_mm' in r:
            gap = r['clearance_mm']
            limit = r.get('min_clearance_mm',0)
            require(number(gap) and number(limit) and limit>=0, '无效活动间隙')
            state = 'blocked' if gap<=0 or gap<limit else 'pass'
            yield item('operate',name,state,'motion.gap',f'活动间隙 {gap} mm。','核对锁紧后的夹死和松旷。',parts=ids)


def check(case,context):
    findings = []
    ctx = dict(context,geometry_cache=({},{}))
    for question,fn in [('insert',insertion),('retain',retention),('operate',operation)]:
        try:
            findings.extend(fn(case.get('assembly',{}),ctx))
        except (KeyError,TypeError,ValueError,IndexError,AttributeError) as exc:
            findings.append(item(question,'@assembly','unknown','assembly.input',str(exc),'补充或刷新装配依据。'))
    return findings
