"""Explicit SimpleCAE bridge, no implicit solver dispatch during a SimpleCAM check."""
import argparse
from copy import deepcopy
import math
import os
from pathlib import Path
import shutil
import subprocess

from .common import digest, number, read, require, save, sha


def run_cli(folder, *args, log, timeout=120):
    home=Path(os.environ.get('SIMPLECAE_HOME', Path.home()/'.codex/skills/simplecae')).resolve()
    py=home/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
    if os.environ.get('SIMPLECAE_PY'):
        py=Path(os.environ['SIMPLECAE_PY']).resolve()
    runner=home/'scripts/simplecae_cli.py'
    require(py.is_file() and runner.is_file(), 'configure SIMPLECAE_HOME and SIMPLECAE_PY')
    result=subprocess.run([str(py),'-I','-B',str(runner),*map(str,args)],cwd=home,timeout=timeout,
                          env=dict(os.environ,PYTHONUTF8='1',PYTHONIOENCODING='utf8'),
                          capture_output=True,encoding='utf8',errors='replace')
    (folder/log).write_text(result.stdout,encoding='utf8')
    if result.returncode:
        (folder/(log+'.error')).write_text(result.stderr,encoding='utf8')
        raise RuntimeError(f"SimpleCAE {args[0]} exited {result.returncode}: {result.stderr[-550:]} {result.stdout[-400:]}")


def request(part, case, spec, root):
    """Bind process and role separately from a local-coordinate static model."""
    condition=spec.get('condition',{})
    source=(Path(root)/part['file']).resolve()
    snapshot={k:part.get(k) for k in ('id','sha256','material','rotation','matrix_mm','lot','process',
                                      'infill','infill_pct','wall_mm','floor_mm','temp_c','stock','sku')}
    inputs=dict(part=snapshot,machine=case['machine'],condition=condition,
                density=case['codesign']['coupling'].get('density_g_cm3',{}).get(part.get('material')),
                mass_model=case['codesign']['coupling'].get('mass',{}).get(part['id']),
                process=case['codesign']['coupling'].get('process',{}))
    return dict(schema='simplecam.cae-request/1',id=spec['id'],part=part['id'],
                scope_sha256=digest(inputs),inputs=inputs,step=str(source),
                physical_release=False)


def condition(case, rules, basis):
    """Convert existing explicit input data to a static solver recipe without paths."""
    fields=('loads','supports','probes','criteria','material','mesh','conditions')
    return dict(model={k:case[k] for k in fields if k in case},regions=rules['regions'],basis=basis)


def prepare(req, folder):
    """Only accepts an explicit linear-static single-solid check. Never edits CAD."""
    import build123d as bd
    folder=Path(folder).resolve()
    require(req['schema']=='simplecam.cae-request/1' and digest(req['inputs'])==req['scope_sha256'],'scope drift')
    src=Path(req['step'])
    profile=req['inputs']['part']
    require(req['part']==profile['id'] and src.suffix.lower() in ('.step','.stp')
            and sha(src)==profile['sha256'],'source STEP changed')
    cfg=req['inputs']['condition']
    model=deepcopy(cfg['model'])
    require(set(model)<=set(('loads','supports','probes','criteria','material','mesh','conditions'))
            and model['loads'] and model['supports'] and cfg['basis'] and isinstance(cfg['basis'],str),
            'supply load and support hypotheses')
    require(model.get('criteria',{}).keys()<={'max_displacement_mm'},'stiffness only')
    require(not any(model.get('conditions',{}).values()),'this bridge accepts conditional screens only')
    sizes=model['mesh']['sizes_mm']
    require(3<=len(sizes)<=8 and all(number(x) and x>0 for x in sizes)
            and all(b<a for a,b in zip(sizes,sizes[1:])), 'at least three refined mesh levels')
    for key in ['loads','supports','probes']:
        for row in model.get(key,[]):
            sel=row['selector']
            require(sel['type']=='interface' and sel['name'] in cfg['regions'], 'declare named regions')
            if key=='loads':
                force=row['total_force_n']
                require(len(force)==3 and all(map(number,force)) and math.hypot(*force)>0,'explicit static force')
    shape=bd.import_step(src)
    require(shape.is_valid and len(shape.solids())==1,'single solid only')
    folder.mkdir(parents=True,exist_ok=False)
    save(folder/'request.json',req)
    shutil.copyfile(src,folder/'part.step')
    h=profile['sha256']
    require(sha(folder/'part.step')==h,'input changed during copy')
    tag='cam-'+req['scope_sha256'][:16]
    rules=dict(schema_version='simplecae-region-rules-1.0',model_id=tag,regions=cfg['regions'])
    save(folder/'rules.json',rules)
    run_cli(folder,'bind-regions',folder/'part.step','--rules',folder/'rules.json','--out',folder/'interface.json',log='bind.json')
    manifest=read(folder/'interface.json')
    binding=read(folder/'interface.json.binding-report.json')
    require(manifest['model_sha256']==h==binding['model_sha256'] and binding['preview']['selection_visible']
            and set(binding['regions'])==set(cfg['regions']), 'unbound faces or hidden selection')
    run_cli(folder,'inspect',folder/'part.step','--out',folder/'geometry.json','--brief',log='inspection.json')
    gm=read(folder/'geometry.json')
    require(gm['geometry_sha256']==h and gm['solid_count']==gm['source_solid_count']==1
            and math.isclose(gm['volume_mm3'],shape.volume,rel_tol=1e-4),'STEP unit or topology mismatch')
    # A curved surface can have a looser box in Gmsh. Use its exact import convention
    # only after checking identity and volume against the source solid.
    box=gm['bbox_mm']
    note='Linear isotropic reference only. Actual material, contacts, gravity, fatigue and drive capacity remain unverified.'
    model.update(schema_version='2.0',model=dict(path='part.step',interface_manifest='interface.json',expected_bbox_mm=box),
                 provenance=dict(task_id=tag,model_id=tag,revision='screen'),notes=note)
    limit=model.get('criteria',{}).get('max_displacement_mm')
    require(limit is None or (number(limit) and limit>0),'displacement criterion')
    claim=('Report maximum displacement as a reading without a pass threshold.' if limit is None else
           f'Maximum nodal displacement magnitude must be at most {limit} mm under the specified static loads.')
    purpose='Evaluate idealized fixture compliance of one part for a dimensional design review.'
    refs=dict(loads=model['loads'],supports=model['supports'])
    check=dict(id='deflection',scenario='fixture',question='How much does the part deflect?',
               user_impact=purpose,method='fem',decision='now',targets=[str(req['part'])],
               reason='Check deformation against assembly and travel tolerances.',required_for_claim=True,
               acceptance=claim,assumptions=['Agent screening assumption. '+cfg['basis'], 'Agent screening assumption. '+note],
               not_assessed=[note],load_path=cfg['basis'],load_basis=str(refs['loads']),support_basis=str(refs['supports']),
               result_criteria=['stiffness'])
    task=dict(schema_version='simplecae-task-1.0',task_id=tag,stage='part',request=purpose,
              scenarios=[dict(id='fixture',use=purpose,success=claim)],checks=[check],unknowns=[note],
              iteration_constraints=['Keep force, support scope and displacement criterion unchanged across revisions.'],
              expected_conditions={'deflection':refs},sources=['part.step','interface.json','rules.json'],cases={'deflection':'case.json'})
    save(folder/'case.json',model)
    save(folder/'task.json',task)
    run_cli(folder,'preview',folder/'case.json','--out',folder/'boundary',log='preview.json')
    run_cli(folder,'task','plan',folder/'task.json',log='plan.json')
    snapshots={name:sha(folder/name) for name in ('task.json','case.json','rules.json','request.json','part.step',
                                                   'interface.json','interface.json.binding-preview.png','boundary/preview.html')}
    save(folder/'ready.json',snapshots)
    return sha(folder/'ready.json')


def solve(folder, approval, budget_seconds):
    """Use only a trusted, prepared local workspace after reviewing its actual faces."""
    folder=Path(folder).resolve()
    require(type(budget_seconds)==int and 10<=budget_seconds<=3000,'budget must be 10..3000 seconds')
    ready=folder/'ready.json'
    require(sha(ready)==approval,'approve current preview digest')
    def unchanged():
        require(sha(ready)==approval and all((folder/p).resolve().is_relative_to(folder) and sha(folder/p)==v
                    for p,v in read(ready).items()),'changed inputs or preview')
        req=read(folder/'request.json')
        require(sha(req['step'])==sha(folder/'part.step')==req['inputs']['part']['sha256'],'CAD changed')
    unchanged()
    job=folder/'job'
    require(not job.exists(),'start with a new directory')
    run_cli(folder,'task','start',folder/'task.json','--out',job,'--brief',log='start.json')
    run_cli(folder,'task','run',job,'--check','deflection','--total-budget-seconds',budget_seconds,
            '--budget-seconds',budget_seconds,'--storage','compact','--timeout','auto','--brief',
            log='run.json',timeout=budget_seconds+120)
    run_cli(folder,'task','status',job,'--brief',log='status.json')
    unchanged()
    require(not read(folder/'status.json').get('changed_inputs'),'solver reports input drift')
    reviews=list((job/'runs').glob('*/design-review.json'))
    require(len(reviews)==1,'inspect solver attempts')
    evidence=bind(read(folder/'request.json'),folder/'interface.json',reviews[0])
    save(folder/'evidence.json',evidence)
    return evidence


def bind(req, interface, review):
    """Reference existing SimpleCAE artifacts. Scope must be recorded at solve/import time."""
    return dict(scope_sha256=req['scope_sha256'],
                **{k:dict(file=str(p.resolve()),sha256=sha(p)) for k,p in [
                     ('interface',interface),('review',review),('signal',review.parent/'analysis/signal.json'),
                     ('result',review.parent/'analysis/result.json')]})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='operation',required=True)
    p=sub.add_parser('prepare')
    p.add_argument('request')
    p.add_argument('folder')
    p=sub.add_parser('solve')
    p.add_argument('folder')
    p.add_argument('--preview-sha256',required=True)
    p.add_argument('--budget-seconds',required=True,type=int)
    args=parser.parse_args()
    if args.operation=='prepare':
        print(prepare(read(args.request),args.folder))
    else:
        print(solve(args.folder,args.preview_sha256,args.budget_seconds))
