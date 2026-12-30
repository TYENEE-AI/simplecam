"""File-only agent boundary. A CAD request is data, never executable instructions."""
from pathlib import Path
import shutil

from . import authority, capability, intent, loop, manufacture, presentation, review
from .common import digest, read, require, save, sha
from .geometry import step_shape


def folder(path):
    out = Path(path).resolve()
    require(not out.exists(), '输出目录已存在，请为这次运行指定一个新目录。')
    out.mkdir(parents=True)
    return out


def plan(path):
    case = read(path)
    require(case.get('schema') == 'simplecam.case/1', '需要 simplecam.case/1 输入。')
    require(isinstance(case.get('design', {}).get('cad'), dict), '请在 design.cad 声明 CAD 工具和可编辑零件。只读 STEP 请用 inspect。')
    root = Path(path).resolve().parent
    intent._relocate(case, root)
    for p in case['parts']:
        if p['stock']:
            require(p.get('file') and p.get('sha256'), '请先绑定标准件的文件和校验值，概念试算请用 plan。')
        if p.get('file') or p['stock']:
            intent.checked(p, root)
    accepted = None
    if 'intent' in case.get('closure', {}):
        _, accepted = intent.verify(case, root)
    decision = loop.plan(case, root)
    candidate = decision['candidate']
    if not candidate:
        return case, decision, None
    order = intent.draft(candidate)
    intent._screen(intent.preflight(candidate, root), order['design_sha256'])
    ids = sorted(authority.outputs(candidate))
    if decision['action']=='build' and accepted and set(ids)<=accepted['native'].keys():
        return case, dict(decision, action='no_edit', candidate=None), None
    if not ids:
        return case, dict(decision, action='no_edit'), None
    request = dict(schema='simplecam.request/1', provider=authority.resolve(candidate),
                   source_sha256=digest(case), action=decision['action'], outputs=ids,
                   order=order, physical_release=False)
    return case, decision, dict(request, request_sha256=digest(request))


def handoff(path, out):
    case, decision, request = plan(path)
    out = folder(out)
    checked = review.evaluate(path, out/'plan', 'plan')
    save(out/'decision.json', decision)
    response = dict(status=decision['action'], plan=str(out/'plan/report.json'),
                    html=str(out/'plan.html'), request=None, physical_release=False)
    presentation.report(checked, out/'plan.html')
    if request:
        save(out/'request.json', request)
        save(out/'return-template.json', dict(schema='simplecam.return/1', provider=request['provider'],
             request_sha256=request['request_sha256'], parts={
                k:{role:dict(file='', sha256='') for role in ('step','native')} for k in request['outputs']}))
        response.update(request=str(out/'request.json'), outputs=request['outputs'],
                        next_step='将工单交给已授权的 CAD 工具，导出 STEP 和可编辑源文件后用 receive 复核。')
    else:
        response.update(next_step='查看 plan.html 和 decision.json。本次没有 CAD 改动工单。')
    save(out/'handoff.json', response)
    return response


def _returned(request, path):
    """Check scope and all digests before importing any submitted geometry."""
    data = read(path)
    require(isinstance(data,dict) and isinstance(data.get('parts'),dict) and set(data)=={'schema','provider','request_sha256','parts'} and
            data['schema']=='simplecam.return/1' and data['provider']==request['provider'] and
            data['request_sha256']==request['request_sha256'] and
            sorted(data['parts'])==request['outputs'], '返回的工单、CAD 工具或零件范围不匹配。')
    root = Path(path).resolve().parent
    records = {}
    for k, row in data['parts'].items():
        require(set(row)=={'step','native'}, '每件必须同时交回 STEP 和原生文件。')
        records[k] = {}
        for role, ref in row.items():
            require(set(ref)=={'file','sha256'} and isinstance(ref['file'], str), '需要 file 和 sha256。')
            rel = Path(ref['file'])
            require(not rel.anchor and '..' not in rel.parts and ':' not in ref['file'], '只接受交付目录中的相对路径。')
            src = (root / rel).resolve()
            require(src.is_relative_to(root) and src.is_file() and src.stat().st_size and
                    sha(src)==ref['sha256'], '文件丢失、越界或内容已变化。')
            ext = src.suffix.lower()
            require(ext and ((ext in ('.step','.stp')) == (role=='step')), '请核对 STEP 与原生文件格式。')
            if role=='native':
                formats = {'simplecad':('.py',), 'solidcraft':('.sc','.json'), 'text-to-cad':('.py',)}
                provider = request['provider']
                require(provider not in formats or ext in formats[provider], '原生文件与 CAD 工具不匹配。')
            records[k][role] = dict(file=str(src), sha256=ref['sha256'])
        require(row['native']['sha256']!=row['step']['sha256'], '原生文件不能是 STEP 的副本。')
    return records


def _export(records, target):
    result = {}
    for index, (k, row) in enumerate(records.items()):
        result[k] = {}
        for role, ref in row.items():
            src = Path(ref['file'])
            # Never interpolate a user-supplied part identifier into the destination path.
            dst = target / (str(index)+'-'+role+src.suffix.lower())
            shutil.copyfile(src, dst)
            require(sha(dst)==ref['sha256'], '交付文件在复制时变化。')
            result[k][role] = intent.reference(dst)
    return result


def _envelope(p, out, config):
    rotation = p.get('rotation')
    require(manufacture.rotation(rotation), '请提供文件坐标到打印坐标的右手旋转矩阵。')
    matrix = [[*row,0] for row in rotation] + [[0,0,0,1]]
    shape = step_shape(dict(p,matrix_mm=matrix), out)
    require(len(shape.solids())==1, '请将多实体模型按零件拆分，并保留每个零件的装配变换。')
    dims = [round(v,6) for v in shape.bounding_box().size]
    expected = p.get('bounds_mm')
    limit = config.get('usable_mm')
    require(not expected or all(abs(x-y)<.05 for x,y in zip(dims,expected)),
            f"{p['id']} 的 STEP 打印包络 {dims} 与声明 {expected} 不符，请核对姿态和尺寸。")
    require(not limit or all(x<=y+1e-5 for x,y in zip(dims,limit)),
            f"{p['id']} 的 STEP 打印包络 {dims} 超出设备可用范围 {limit}。")
    return dims


def _collect(case, out, targets):
    config, _ = capability.profile(case['machine'])
    context = dict(root=out, out=out, profile=config)
    for p in case['parts']:
        if p['id'] not in targets:
            continue
        if config['process']=='fdm':
            _envelope(p, out, config)
        rows, extra = manufacture.inspect(p, context, rerun=config['process']=='fdm')
        if rows and not extra:
            save(out/('dfm-unavailable-'+digest(p['id'])+'.json'), rows)
        if extra.get('dfm'):
            p['dfm'] = extra['dfm']
    return case


def summarize(report, html):
    rows = report['findings']
    status = next((s for s in ('blocked','unknown','warning') if any(f['status']==s for f in rows)), 'review')
    primary = next((f for f in rows if f['status']==status), {})
    steps = report.get('handoff',{}).get('next',[])
    action = primary.get('action') if status=='blocked' or not steps else steps[0]
    return dict(status=status, html=str(html), physical_release=False,
                questions={k:v['status'] for k,v in report['questions'].items()},
                report_sha256=report['report_sha256'],
                next_step=action or '核对未覆盖的工况、切片和实测要求。')


def receive(path, request, returned, out, *, previous=None, baseline=None):
    original, _, expected = plan(path)
    require(bool(previous)==bool(baseline),'对照复核需要同时提供 --baseline 和 --previous。')
    require(expected and digest(read(request))==digest(expected), '工单已过期或被改动，请重新运行 handoff。')
    records = _returned(expected, returned)
    out = folder(out)

    def export(order, target):
        require(digest(order)==digest(expected['order']), 'CAD 工单与复验输入不一致。')
        return _export(records, target)

    log = loop.run(original, out/'loop', export, Path(path).resolve().parent,
                   collect=lambda c, d: _collect(c, d, records), previous=previous, baseline=baseline)
    case = out/'loop/case.json'
    report = out/'loop/review/report.json'
    doc = read(report)
    presentation.report(doc, out/'report.html', case=case, previous=previous)
    summary = dict(summarize(doc, out/'report.html'), loop_status=log['status'],
                   closed=log.get('closed', []), report=str(report), case=str(case),
                   provider=expected['provider'], request_sha256=expected['request_sha256'],
                   native_evidence='file_and_digest_only')
    save(out/'result.json', summary)
    return summary


def identity(n):
    return [[int(i==j) for j in range(n)] for i in range(n)]


def inspect(path, profile, out):
    """Neutral STEP has no inferred editable dimensions or assembly promises."""
    config = presentation.load_profile(profile)
    part = dict(id='part', stock=False, material=config['material'], rotation=identity(3),
                matrix_mm=identity(4), **intent.reference(path))
    shape = step_shape(part, '.')
    require(len(shape.solids())==1, 'inspect 接受单个实体。多个零件请使用装配 case。')
    part['bounds_mm'] = [round(v, 5) for v in shape.bounding_box().size]
    case = dict(schema='simplecam.case/1', project=Path(path).stem, revision=part['sha256'][:12],
                intent='单件 STEP 原姿态预检，未声明装配关系。', parts=[part], fits=[], machine=config['machine'],
                closure=dict(localcheck=dict(parts=['part'],grid=16,feature_scan=True)))
    out = folder(out)
    save(out/'case.json', case)
    report = review.evaluate(out/'case.json', out/'review', rerun=['part'])
    presentation.report(report, out/'report.html', case=out/'case.json')
    result = dict(summarize(report, out/'report.html'), report=str(out/'review/report.json'),
                  localcheck=report['codesign']['stages']['localcheck']['status'],
                  bounds_mm=part['bounds_mm'], volume_mm3=round(shape.volume, 5))
    save(out/'result.json', result)
    return result


def pack(request, parts, out):
    """Convenience for CAD owners. Only copy explicit caller-supplied files."""
    job = read(request)
    require(job.get('schema')=='simplecam.request/1' and
            job['request_sha256']==digest({k:v for k,v in job.items() if k!='request_sha256'}),
            '工单校验失败。')
    require(sorted(p[0] for p in parts)==job['outputs'], '请逐一提供工单指定的零件。')
    out = folder(out)
    records = {k:dict(step=intent.reference(step), native=intent.reference(native))
               for k, step, native in parts}
    copied = _export(records, out)
    for row in copied.values():
        for ref in row.values():
            ref['file'] = Path(ref['file']).name
    path = out/'return.json'
    save(path, dict(schema='simplecam.return/1', provider=job['provider'],
                    request_sha256=job['request_sha256'], parts=copied))
    _returned(job, path)
    return dict(returned=str(path), provider=job['provider'], physical_release=False)
