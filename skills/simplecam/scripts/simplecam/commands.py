"""Short user-facing commands layered over the review engine."""
from pathlib import Path
from . import authority

PUBLIC = ('doctor','setup','report','inspect','demo','handoff','receive','pack-return','export-step','schema')


def register(commands):
    help_text = ('检查安装和 CAD 工具', '离线填写打印条件', '打开已有检查结果的离线视图',
                 '检查单个 STEP', '跑一遍真实的孔轴配合回改', '在 CAD 前生成受限工单',
                 '复核 CAD 交回的源文件和 STEP', '打包 CAD 返回清单', '用已有 CAD 工具导出 STEP', '查看 Agent 文件协议')
    for name, label in zip(PUBLIC, help_text):
        p = commands.add_parser(name, help=label, description=label)
        if name in ('demo','export-step'):
            p.add_argument('provider', choices=authority.ENGINES)
        if name in ('report','inspect','handoff','receive'):
            p.add_argument('input', type=Path)
        if name == 'export-step':
            p.add_argument('product')
        if name in ('setup','demo','inspect'):
            p.add_argument('--profile', type=Path, required=name=='inspect')
        if name in ('report','setup'):
            p.add_argument('--html', type=Path, required=True)
        elif name not in ('doctor','schema'):
            p.add_argument('--out', type=Path, required=True, help='新的输出目录')
        if name in ('report','receive'):
            p.add_argument('--previous', type=Path)
        if name=='report':
            p.add_argument('--case', type=Path)
        if name=='pack-return':
            p.add_argument('request', type=Path)
            p.add_argument('--part', action='append', required=True, nargs=3, metavar=('ID','STEP','NATIVE'))
        if name=='receive':
            p.add_argument('--request', type=Path, required=True)
            p.add_argument('--returned', type=Path, required=True)
            p.add_argument('--baseline', type=Path)


def dispatch(a):
    from . import doctor, exchange, presentation
    from .common import read
    if a.command=='doctor':
        return doctor.inspect()
    if a.command=='schema':
        return read(Path(__file__).resolve().parents[2]/'assets'/'exchange.schema.json')
    if a.command=='setup':
        return presentation.setup(a.html, initial=a.profile)
    if a.command=='report':
        return presentation.report(a.input, a.html, case=a.case, previous=a.previous)
    if a.command=='inspect':
        return exchange.inspect(a.input, a.profile, a.out)
    if a.command=='handoff':
        return exchange.handoff(a.input, a.out)
    if a.command=='pack-return':
        return exchange.pack(a.request, a.part, a.out)
    if a.command=='receive':
        return exchange.receive(a.input, a.request, a.returned, a.out, previous=a.previous, baseline=a.baseline)
    if a.command=='export-step':
        from .cad_providers import export_step
        return dict(step=export_step(a.provider, a.out, product=a.product), physical_release=False)
    from .walkthrough import run
    return run(a.provider, a.out, a.profile)
