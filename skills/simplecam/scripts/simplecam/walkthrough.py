"""A small consumer of the same public file handoff as an external CAD skill."""
from copy import deepcopy
from pathlib import Path

from . import cad_providers, exchange, intent, presentation, review
from .common import read, require, save

EXAMPLES = Path(__file__).resolve().parents[2] / 'assets' / 'examples'


def run(provider, out, profile=None):
    config = presentation.load_profile(profile or EXAMPLES/'profile.json')
    cad_providers.executable(provider)
    out = exchange.folder(out)
    case = read(EXAMPLES/'bushing.json')
    case['machine'] = config['machine']
    case['parts'][1]['material'] = config['material']
    case['design']['cad']['provider'] = case['dfma']['drivers'][0]['owner'] = provider
    # Fixture generation ends here. Pin geometry stays immutable throughout planning and rebuilding.
    stock = cad_providers.build_demo(provider, out/'stock', part='pin')
    case['parts'][0].update(stock['step'])
    source = out/'case.json'
    save(source, case)
    job = exchange.handoff(source, out/'handoff')
    if not job['request']:
        save(out/'result.json', job)
        return job
    request = read(job['request'])
    require(request['outputs']==['sleeve'] and request['action']=='rebuild', '示例应只调整导套。')
    edit, = request['order']['parameters']
    require(edit['part']=='sleeve' and edit['name']=='bore', '意外的参数范围。')
    # A read-only counterexample, built after the decision. It never feeds the proposed value.
    before = deepcopy(case)
    for key in ['design','dfma']:
        before.pop(key)
    before['probe_fits'] = True
    sample = cad_providers.build_demo(provider, out/'control', bore_mm=case['fits'][0]['values_mm'][0])
    before['parts'][1].update(sample['step'])
    before['fits'][0]['source_hashes'] = {p['id']:p['sha256'] for p in before['parts']}
    save(out/'control/case.json', before)
    report = review.evaluate(out/'control/case.json', out/'control/review', rerun=['sleeve'])
    presentation.report(report, out/'control/report.html', case=out/'control/case.json')
    transfer = out/'transfer'
    updated = cad_providers.build_demo(provider, transfer, bore_mm=edit['value_mm'])
    response = read(out/'handoff/return-template.json')
    for role in ('step','native'):
        ref = updated[role]
        response['parts']['sleeve'][role] = dict(ref, file=Path(ref['file']).relative_to(transfer).as_posix())
    save(transfer/'return.json', response)
    result = exchange.receive(source, job['request'], transfer/'return.json', out/'verified')
    after = read(result['report'])
    # The control was not an accepted revision. Compare it visually only.
    presentation.report(after, out/'report.html', case=result['case'], previous=report)
    intent.checked(stock['step'], out)
    paths = {x['question']:x['status'] for x in after['findings'] if x['code']=='path.sweep'}
    result.update(html=str(out/'report.html'), before=str(out/'control/report.html'),
                  stock_sha256=stock['step']['sha256'], preflight=job['html'], paths=paths,
                  bore_mm=[case['fits'][0]['values_mm'][0],edit['value_mm']],
                  control_blocked=[x['code'] for x in report['findings'] if x['status']=='blocked'])
    save(out/'result.json', result)
    return result
