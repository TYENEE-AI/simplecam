"""Read-only model, preset and toolpath checks. Slicer execution belongs to print3d."""
import hashlib
import io
import json
from collections import Counter
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import numpy as np
from .common import STATES, digest, item, key_by_id, require, sha
from .gcode_readback import compare,paths

# Byte limits for private snapshots. Never extract untrusted ZIP entries to disk.
LIMIT=256*1024**2


def snapshot(ref,root):
    path=root/ref['file']
    require(path.stat().st_size<=LIMIT,'artifact exceeds limit')
    data=path.read_bytes()
    require(hashlib.sha256(data).hexdigest()==ref['sha256'],'file digest changed')
    return data


def read_artifact(ref,root):
    """Detect content, not just the suffix. Paths are relative to the case."""
    data=snapshot(ref,root)
    if not data.startswith(b'PK'):
        require(str(ref['file']).lower().endswith(('.gcode','.gco')),'unsupported container')
        return 'gcode',None,{},[('toolpath',data)]
    with ZipFile(io.BytesIO(data))as z:
        files={m.filename.lower():m for m in z.infolist()}
        require(len(files)==len(z.infolist()) and len(files)<=4096 and
                sum(f.file_size for f in files.values())<=LIMIT,'ambiguous or oversized package')
        model=files.get('3d/3dmodel.model')
        cfg=files.get('metadata/project_settings.config')
        jobs=[(k,z.read(v)) for k,v in files.items()if k.endswith('.gcode')]
        require(model or jobs,'no model or toolpath')
        settings=json.loads(z.read(cfg)) if cfg else {}
        require(isinstance(settings,dict),'project settings')
        kind='sliced' if jobs else 'project' if cfg else 'model'
        return kind,z.read(model) if model else None,settings,jobs


def meshes(xml,refs,root):
    """Flat Core 3MF meshes in mm. Components and external resources require a reader of their own."""
    require(b'<!' not in xml.replace(b'\0',b''),'unsupported XML declarations')
    doc=ET.fromstring(xml)
    require(doc.get('unit','millimeter')=='millimeter','unsupported units')
    objects=doc.findall('./{*}resources/{*}object')
    models={m.attrib['id']:m for m in objects}
    require(len(objects)==len(models) and models,'invalid model table')
    items=doc.findall('./{*}build/{*}item')
    require(items,'empty build')
    by_code={v['code']:v for v in refs}
    require(len(by_code)==len(refs),'ambiguous part code')
    if refs:
        require(Counter(models[i.attrib['objectid']].get('partnumber') for i in items)==Counter(by_code.keys()),
                'different build inventory')
    results=[]
    for build in items:
        obj=models[build.attrib['objectid']]
        require(build.get('printable','1')in ('1','true') and obj.find('{*}components') is None,
                'unsupported nonprinting or component object')
        code=obj.get('partnumber')
        points=np.asarray([[v.get(k)for k in 'xyz'] for v in obj.findall('./{*}mesh/{*}vertices/{*}vertex')],float)
        faces=np.asarray([[t.get(k)for k in ('v1','v2','v3')]for t in obj.findall('./{*}mesh/{*}triangles/{*}triangle')],int)
        require(len(points)>3 and len(faces)>3 and np.isfinite(points).all()
                and faces.min()>=0 and faces.max()<len(points),'empty or invalid mesh')
        mat=np.asarray(build.get('transform','1 0 0 0 1 0 0 0 1 0 0 0').split(),float).reshape(4,3)
        require(np.isfinite(mat).all()and abs(np.linalg.det(mat[:3])-1)<1e-5 and
                np.allclose(mat[:3].T@mat[:3],np.eye(3),atol=1e-5,rtol=0),'non-rigid transform')
        xyz=points@mat[:3]+mat[3]
        require(np.isfinite(xyz).all(),'invalid placement')
        lo,hi=xyz.min(axis=0),xyz.max(axis=0)
        tri=xyz[faces]
        area=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)/2
        require(float(area.sum())>0,'no surface')
        bed=area[(abs(tri[:,:,2])<1e-5).all(axis=1)].sum()
        row=dict(code=code,object_id=obj.attrib['id'],triangles=len(faces),bounds_mm=[lo.tolist(),hi.tolist()],
                 bed_plane_mm2=float(bed),transform=mat.tolist())
        if refs:
            model=by_code[code]
            stl=snapshot(model['stl'],root)
            require(len(stl)==84+50*len(faces) and int.from_bytes(stl[80:84],'little')==len(faces),
                    'expected matching binary STL')
            binary=np.frombuffer(stl,dtype=[('normal','<3f4'),('v','<9f4'),('attr','<u2')],offset=84)
            error=float(abs(points[faces]-binary['v'].reshape(-1,3,3)).max())
            require(error<1e-4,'different STL or triangle ordering')
            require(np.allclose(mat[:3],model.get('layout_rotation',np.eye(3)),atol=1e-6,rtol=0),
                    'build rotation differs from manifest')
            row.update(part=model['id'],max_vertex_error_mm=error)
        results.append(row)
    return results


def inspect(plate,ctx,preset):
    root=ctx['root'];profile=ctx['profile']
    models=plate.get('parts',[])
    require(plate.get('role','production') in ('production','sample'),'unrecognized plate role')
    codes=key_by_id(models)
    parts=ctx['parts'];materials=set()
    issues=[];ref=plate['input']
    def note(state,code,msg):
        if not any(q['code']==code and q['detail']==msg for q in issues):
            issues.append(dict(status=state,code=code,detail=msg))
    kind,xml,settings,jobs=read_artifact(ref,root)
    data=dict(id=plate['id'],kind=kind,role=plate.get('role','production'),sha256=ref['sha256'],
              members=list(codes),meshes=[],paths=[],issues=issues)
    if data['role']=='production' and not models:note('unknown','unbound','模型没有关联 CAD 实例。')
    for pid,v in codes.items():
        p=parts[pid]
        if p['stock'] or p['sha256']!=v['source_sha256'] or p['rotation']!=v['rotation'] or sha(root/p['file'])!=p['sha256']:
            note('blocked','identity',pid+' 的几何、打印方向或库存身份不符。')
        if p.get('display_only'):note('unknown','display',pid+' 仍是展示件，不得直接投产。')
        materials.add(p['material'])
    materials=sorted(materials or plate.get('materials',[]))
    if plate.get('materials') and set(materials)!=set(plate['materials']):
        note('blocked','material','盘材料声明与零件不一致。')
    data['scope_sha256']=digest(dict(plate=plate['id'],input_sha256=ref['sha256'],parts=models,
        machine=profile,preset=preset,materials=materials,role=data['role']))
    if profile.get('process','fdm')!='fdm':note('unknown','process','仅支持 FDM 回读。')
    if xml is not None:
        try:
            data['meshes']=meshes(xml,models,root)
        except (ValueError,KeyError,OSError,ET.ParseError,IndexError,TypeError)as e:
            note('unknown','mesh',str(e)[:160])
    else:note('unknown','geometry','缺少源盘上的网格和摆放信息。')
    size=profile.get('build_mm')
    for m in data['meshes']:
        lo,hi=m['bounds_mm']
        if size and any(a< -1e-4 or b>v+1e-4 for a,b,v in zip(lo,hi,size)):
            note('blocked','bed','模型超出矩形成型空间。')
        if m['bed_plane_mm2']==0:note('unknown','contact','未测得直接贴床面积，需核验底座或支撑。')
        inset=profile.get('inset_mm',0)
        if data['role']=='production' and size and any(lo[i]<inset-1e-4 or hi[i]>size[i]-inset+1e-4 for i in (0,1)):
            note('unknown','inset','模型触及预留边距。')
    if not size:note('unknown','size','缺少成型范围。')
    linked=plate.get('slice')
    if linked:
        require(not jobs,'multiple competing slice sources')
        _,_,extra,jobs=read_artifact(linked,root)
        data['slice_sha256']=linked['sha256']
        if linked.get('scope_sha256')!=data['scope_sha256']:
            note('blocked','stale','切片与当前盘、零件或工艺摘要不匹配。')
    else:
        extra={}
        if jobs:note('unknown','unbound','仅回读路径，缺少与源盘关联的独立切片记录。')
    for s in [settings,extra]:
        if s:
            check=compare(s,profile,materials,preset)
            data.setdefault('preset_checks',[]).append(check)
            if check['mismatch']:note('blocked','profile','工程预设不符 '+', '.join(check['mismatch']))
            if check['missing']:note('unknown','profile','工程预设待核 '+', '.join(check['missing']))
    if not jobs:
        note('unknown','unsliced','未找到切片路径，请用现有真实设备和材料预设完成切片。')
    for filename,content in jobs:
        job=paths(content,profile,materials,preset)
        job.update(member=filename,sha256=hashlib.sha256(content).hexdigest())
        data['paths'].append(job)
        if job['issues']['mismatch']:note('blocked','preset','切片参数不符 '+', '.join(job['issues']['mismatch']))
        if job['issues']['missing']:note('unknown','metadata','切片缺少预设证据 '+', '.join(job['issues']['missing']))
        if job['conflicting_fields'] or job['unverified']:note('unknown','coverage','路径存在未支持的语义或字段冲突。')
        if job['out_of_bed']:note('blocked','path','沉积路径超出标称矩形成型空间。')
        if job.get('generator','') and job['generator'].startswith('BambuStudio '):
            if linked and linked.get('gcode_sha256') and linked['gcode_sha256']!=job['sha256']:
                note('blocked','identity','G-code 与工单中记录的路径摘要不一致。')
            if linked and linked.get('receipt'):
                result=json.loads(snapshot(linked['receipt'],root))
                records=result.get('sliced_plates',[])
                if result.get('return_code')!=0 or len(records)!=1:
                    note('blocked','result','切片器返回失败或盘号不明确。')
                else:
                    q=records[0]
                    job['cli']=dict(seconds=q['total_predication'],grams=sum(x['total_used_g'] for x in q['filaments']),
                            warning=q.get('warning_message','')[:450],support_s=q['feature_type_times'].get('Support',0))
                    if job['cli']['warning']:note('unknown','slicer_warning',job['cli']['warning'])
                    for k,v,limit in [('grams',job['mass_g'],.02),('seconds',job['seconds'],2)]:
                        if v is not None and abs(job['cli'][k]-v)>limit:
                            note('blocked','result','工单与 G-code 的时间或用量不匹配。')
            if linked and xml and extra:
                from .bambu_components import check
                try:
                    data['roundtrip']=check(xml,snapshot(linked,root))
                    if data['roundtrip']['max_vertex_error_mm']>.0001:
                        note('unknown','component','切片工程三角形顺序或实际几何与源盘有差异。')
                except Exception as e:note('unknown','component',str(e)[:180])
            else:note('unknown','component','缺源盘或切片工程实体，未对比切片前后坐标。')
            if preset.get('user_preset') is False:
                note('warning','trial','本机内置系统预设试切。核对打印板、实际耗材与机器配置。')
            if linked and linked.get('material_assumed'):note('warning','material_assumed','试片材料只用于数字试切。')
            if job['support_layers']:note('unknown','removal','有支撑路径，须复核接触面和拆除空间。')
            if job['bounds_mm'] and size and data['role']=='production':
                lo,hi=job['bounds_mm']
                margin=min(*lo[:2],size[0]-hi[0],size[1]-hi[1])
                job['xy_margin_mm']=margin
                if margin+1.e-4<profile.get('inset_mm',0):note('unknown','path_inset','含支撑与裙边的沉积路径触及预留边距。')
        if data['meshes'] and job['bounds_mm']:
            lower,upper=job['bounds_mm']
            h=profile.get('layer_mm')or 0
            if max(m['bounds_mm'][1][2]for m in data['meshes'])>upper[2]+h+1.e-5:
                note('unknown','height','挤出路径未覆盖源盘高度。')
            for m in data['meshes']:
                a,b=m['bounds_mm']
                if any(lower[i]>=b[i] or upper[i]<=a[i] for i in (0,1)):
                    note('unknown','footprint','盘上模型与挤出路径投影不相交。')
    if len(jobs)>1:note('unknown','multiplicity','已逐盘检查，仍需分别绑定源盘和输出盘。')
    data['status']=max((r['status']for r in issues),key=STATES.index,default='pass')
    return data


def analyze(case,ctx):
    cfg=case['closure']['slicing']
    inputs=key_by_id(cfg.get('plates',[]))
    findings=[];rows=[];coverage=Counter()
    for key,p in inputs.items():
        try:
            row=inspect(p,ctx,p.get('preset',cfg.get('preset',{})))
        except Exception as e:
            row=dict(id=key,status='unknown',kind='unverified',members=[],paths=[],meshes=[],
                     issues=[dict(status='unknown',code='artifact',detail=str(e)[:160])])
        rows.append(row)
        coverage.update(row['members'])
        if row['issues']:
            for issue in row['issues']:
                findings.append(item('make','@plate/'+key,issue['status'],'evidence.slice.'+issue['code'],
                    issue['detail'],'按当前盘与实际预设复查，保留未覆盖项。',parts=row['members']))
        else:findings.append(item('make','@plate/'+key,'pass','evidence.slice.checked',
              '已核关联及已支持的切片路径条件。','核验实物工艺、换料和首层。',parts=row['members']))
    if not inputs:findings.append(item('make','@slicing','unknown','evidence.slice.missing',
                                        '缺少盘文件。','提供带摘要的模型和预设。'))
    required={k for k,v in ctx['parts'].items()if not v['stock'] and not v.get('display_only')}
    missing=required-coverage.keys()
    if missing:findings.append(item('make','@slicing','unknown','evidence.slice.members',
                    '部分实例没有关联制造盘。','追加制造盘或说明排除原因。',parts=sorted(missing)))
    if any(v>1 for v in coverage.values()):findings.append(item('make','@slicing','unknown',
                    'evidence.slice.duplicate','重复计入生产实例。','区分实例与首件。'))
    summary=dict(files=len(rows),kinds=dict(Counter(r['kind']for r in rows)),
                 production=sum(r.get('role')=='production' for r in rows),
                 instances=len(coverage),meshes=sum(len(r['meshes'])for r in rows),
                 stl_matches=sum('part'in m for r in rows for m in r['meshes']),
                 matched_triangles=sum(m['triangles']for r in rows for m in r['meshes']if 'part'in m),
                 gcode_members=sum(len(r['paths'])for r in rows),
                 checked=sum(r['status']=='pass'for r in rows),
                 component_triangles=sum(r.get('roundtrip',{}).get('triangles',0) for r in rows),
                 supported=sum(job.get('support_layers',0)>0 for r in rows for job in r['paths']),
                 model_layers=sum(job.get('model_layers',0)for r in rows for job in r['paths']))
    return dict(schema='simplecam.slicing/1',status=max((r['status']for r in findings),key=STATES.index),
                summary=summary,plates=rows,findings=findings,physical_release=False,print_authorized=False,
                scope='Read-only Core 3MF, declared linear deposition or marked Bambu print regions. No device control, firmware simulation or manufacturing release.')
