"""Dimensional coupons. Independent positions within a build are not independent print runs."""
import json,os,tempfile
from collections import defaultdict
from pathlib import Path
from statistics import median
from .common import digest,key_by_id,number,read,require,sha

def text_id(v):
    return isinstance(v,str) and 0<len(v.strip())<=120 and all(ord(c)>=32 for c in v)

def fingerprint(v):
    return isinstance(v,str) and len(v)==64 and all(c in '0123456789abcdef' for c in v)

def clean_read(path):
    def unique(pairs):
        values=dict(pairs)
        require(len(values)==len(pairs),'duplicate JSON field')
        return values
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),object_pairs_hook=unique)

def validate(kit):
    require(kit['schema']=='simplecam.gauges/1' and kit['units']=='mm' and text_id(kit['id']),'kit identity')
    samples=kit['specimens']
    require(isinstance(samples,list) and all(map(text_id,samples)) and
            3<=len(samples)==len(set(samples)),'three or more distinct specimens required')
    measures=key_by_id(kit['measures']);tests=key_by_id(kit['tests'])
    require(measures and kit['profiles'],'empty campaign')
    for p in kit['profiles'].values():
        require(all(text_id(p[k])for k in ('model','material','plate','process')) and
                all(number(p[k]) and p[k]>0 for k in ('nozzle_mm','layer_mm')) and
                fingerprint(p['preset_sha256']) and fingerprint(p['slice_sha256']),'process identity')
    for f in measures.values():
        kind=f['kind']
        require(kind in ('bore','pin','bore_pitch','pin_pitch') and
                f['axis']in ('X','Y','Z') and f['direction']in ('X','Y','Z')and
                number(f['nominal_mm'])and f['nominal_mm']>0 and number(f['review_mm'])and
                0<f['review_mm']<f['nominal_mm'],'measurement definition')
        if kind.endswith('_pitch'):
            ends=f['ends']
            require(len(ends)==len(set(ends))==2 and all(measures[k]['kind']==kind[:-6]
                and measures[k]['direction']==f['axis']==f['direction'] and
                measures[k]['part']==f['part']for k in ends),'pitch requires two diameters on the same part')
        else:require(f['axis']!=f['direction'],'measurement must cross the axis')
    for x in tests.values():
        require(number(x['clearance_mm'])and text_id(x['series']),'fit test')
    return measures,tests

def seal(kit):
    validate(kit)
    doc={k:v for k,v in kit.items()if k!='kit_sha256'}
    return dict(doc,kit_sha256=digest(doc))

def analyze(kit,form):
    require(seal(kit)==kit and form['schema']=='simplecam.measurements/1'
            and form['kit_sha256']==kit['kit_sha256'],'wrong kit or changed manifest')
    measures,tests=validate(kit)
    require(form['origin']in ('observed','simulation')and form['state']=='complete','unfinished measurement')
    require(all(form.get(k)is True for k in ('cooled','zeroed','as_printed','same_process','inside_checked')),
            'cooling, tool suitability, original geometry and process must be confirmed')
    proc=kit['profiles'][form['profile']]
    require(form['slice_sha256']==proc['slice_sha256'],'slice changed')
    tracked=('device_id','lot','conditioning','run_id','instrument')
    require(all(text_id(form[k])for k in tracked),'missing run, device, lot, tool or conditioning')
    resolution=form['resolution_mm'];unc=form['instrument_uncertainty_mm']
    require(all(number(v)and 0<v<=1 for v in (resolution,unc))and unc>=resolution/2,'instrument resolution or error')
    # Absolute instrument error is assumed inclusive of digitisation. No averaging away of systematic error.
    ctx={k:v for k,v in proc.items()if k in ('model','material','process','plate','layer_mm','nozzle_mm','preset_sha256')}
    ctx.update({k:form[k].strip()for k in ('device_id','lot','conditioning')})
    samples=key_by_id(form['samples'])
    require(set(samples)==set(kit['specimens']),'wrong or missing specimen')
    values=defaultdict(list);feel=defaultdict(list);warnings=[]
    for name in kit['specimens']:
        s=samples[name];mm=s['mm'];fits=s['fits']
        require(isinstance(mm,dict)and isinstance(fits,dict)and mm.keys()==measures.keys()and
                fits.keys()==tests.keys(),'missing or extra reading')
        for k,m in measures.items():
            x=mm[k]
            require(number(x)and x>0,'invalid reading '+name+'/'+k)
            require(abs(x/resolution-round(x/resolution))<1e-5,'reading off instrument grid '+name+'/'+k)
            u=unc
            if m['kind'].endswith('_pitch'):
                a,b=(mm[z]for z in m['ends'])
                require(number(a) and number(b) and x>a+b,'invalid outer span')
                x-=(a+b)/2
                u=2*unc
            d=x-m['nominal_mm']
            require(abs(d)<=m['review_mm']+1e-9,'confirm out-of-range reading '+name+'/'+k)
            values[k].append(dict(specimen=name,value_mm=round(x,9),delta_mm=round(d,9),
                                  uncertainty_mm=round(u,9)))
        ranks=defaultdict(list)
        for k,t in tests.items():
            status=fits[k]
            require(status in ('blocked','tight','smooth','loose'),'incomplete fit check '+name+'/'+k)
            feel[k].append(status)
            ranks[t['series']].append((t['clearance_mm'],('blocked','tight','smooth','loose').index(status)))
        for series,pairs in ranks.items():
            ordered=sorted(pairs)
            if any(x[1]>y[1]for x,y in zip(ordered,ordered[1:])):
                warnings.append(dict(code='fit_order',specimen=name,series=series))
    bands=[]
    for k,m in measures.items():
        obs=values[k];d=[r['delta_mm']for r in obs]
        bound=max(abs(t['delta_mm'])+t['uncertainty_mm']for t in obs)
        bands.append(dict(id=k,part=m['part'],index=m.get('index'),ends=m.get('ends',[]),kind=m['kind'],axis=m['axis'],direction=m['direction'],nominal_mm=m['nominal_mm'],
            observed_bound_mm=round(bound,9),bias_mm=median(d),range_mm=[min(d),max(d)],readings=obs))
    for series in sorted({x['series']for x in tests.values()}):
        members=[k for k,v in tests.items()if v['series']==series]
        for name in samples:
            if not any(samples[name]['fits'][k]=='smooth'for k in members):
                warnings.append(dict(code='no_smooth_fit',specimen=name,series=series))
        if not any(all(v=='smooth' for v in feel[k])for k in members):
            warnings.append(dict(code='no_common_smooth_fit',series=series))
        for k in members:
            if 'blocked'in feel[k]and 'loose'in feel[k]:
                warnings.append(dict(code='inconsistent_fit',series=series,test=k))
    fit_results=[dict(t,outcomes=feel[k],all_smooth=all(a=='smooth'for a in feel[k]),
            review=any(e['series']==t['series']for e in warnings))for k,t in tests.items()]
    return dict(schema='simplecam.gauge-result/1',origin=form['origin'],kit_sha256=kit['kit_sha256'],
        scope=ctx,scope_sha256=digest(ctx),run_id=form['run_id'].strip(),specimens=len(samples),
        observations_sha256=digest(form),bands=bands,fit_results=fit_results,warnings=warnings,
        authority='screening_only',physical_release=False,compensation_applied=False)

def record(kit,form):
    return dict(schema='simplecam.measured-process/1',kit=kit,observations=form,result=analyze(kit,form))

def publish(kit_path,form_path,library):
    """Immutable per-build observation, deduped by physical device and print-run id."""
    data=record(clean_read(kit_path),clean_read(form_path))
    r=data['result']
    require(r['origin']=='observed','simulations cannot enter the process library')
    root=Path(library).resolve()/'observed'
    root.mkdir(parents=True,exist_ok=True)
    target=root/(digest([r['scope']['device_id'],r['run_id']])+'.json')
    # Publish only complete data. Never replace an existing build, including concurrent imports.
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=root,delete=False)as tmp:
        json.dump(data,tmp,ensure_ascii=False,allow_nan=False,indent=2)
    try:
        try:
            if os.name=='nt':os.rename(tmp.name,target)  # Windows atomic, no replacement
            else:os.link(tmp.name,target)
        except FileExistsError:require(clean_read(target)==data,'run id already used with different measurements')
    finally:Path(tmp.name).unlink(missing_ok=True)
    return dict(record=dict(file=str(target),sha256=sha(target)),scope_sha256=r['scope_sha256'],
                run_id=r['run_id'],specimens=r['specimens'],warnings=r['warnings'],physical_release=False)

def load(ref,root):
    p=Path(root)/ref['file']
    require(sha(p)==ref['sha256'],'measurement record changed')
    data=clean_read(p)
    require(data==record(data['kit'],data['observations']),'inconsistent derived process record')
    return data['result']

def render(kit,dst):
    require(kit==seal(kit),'kit seal')
    from .gauge_form import pair_kit
    require('layout'in kit and 'names'in kit,'this page requires the four-piece axial layout')
    cs=[m['index'] for m in kit['measures'] if m['part']=='C']
    require(cs,'missing ladder measurement')
    expected=pair_kit(kit['layout'],kit['profiles'],hole=cs[0]+1,kit_id=kit['id'])
    require(all(kit[k]==expected[k]for k in ('specimens','measures','tests','names')),
            'measurement form and coupon geometry differ')
    page=(Path(__file__).resolve().parents[2]/'assets/gauge.html').read_text(encoding='utf8')
    raw=json.dumps(kit,ensure_ascii=False,allow_nan=False).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')
    Path(dst).write_text(page.replace('@@KIT@@',raw),encoding='utf8')
    return dict(file=str(dst),kit_sha256=kit['kit_sha256'])


def inventory(library):
    """List immutable runs grouped by device, material lot, process and kit."""
    groups={}
    for p in sorted((Path(library).resolve()/'observed').glob('*.json')):
        ref=dict(file=str(p),sha256=sha(p))
        r=load(ref,Path('.'))
        require(r['origin']=='observed' and p.stem==digest([r['scope']['device_id'],r['run_id']]),
                'misplaced or simulated record')
        key=digest([r['scope_sha256'],r['kit_sha256']])
        g=groups.setdefault(key,dict(scope=r['scope'],scope_sha256=r['scope_sha256'],
            kit_sha256=r['kit_sha256'],runs=[],observed_bounds_mm={},specimens=0,warnings=[]))
        g['runs'].append(dict(run_id=r['run_id'],record=ref))
        g['specimens']+=r['specimens']
        g['warnings']+=[dict(run_id=r['run_id'],warning=x)for x in r['warnings']]
        for b in r['bands']:
            bounds=g['observed_bounds_mm']
            bounds[b['id']]=max(bounds.get(b['id'],0.),b['observed_bound_mm'])
    return dict(schema='simplecam.measurement-library/1',groups=list(groups.values()),physical_release=False)
