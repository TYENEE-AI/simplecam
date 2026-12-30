"""Drawing references, not printer fits. All diameters and intervals in millimetres."""
from pathlib import Path
from .common import number, read, require
from .connections import span

EPS=1e-8


def catalogue(extra=None):
    lib=read(Path(__file__).resolve().parents[2]/'assets/joining.json')
    if not extra:return lib
    require(set(extra)<={'sources','threads','inserts'},'unknown joining catalogue category')
    for group,records in extra.items():
        for key,r in records.items():
            require(key.strip() and key not in lib[group],'new identifier required for a hardware revision')
            lib[group][key]=r
    for ref in extra.get('sources',{}).values():
        require(all(isinstance(ref.get(k),str)and ref[k].strip()for k in ('title','revision','reference')),
                'provide dated drawing and source')
    for group,fields in [('threads',['nominal_mm','pitch_mm']),('inserts',['pilot_mm','length_mm','min_depth_mm','min_wall_mm'])]:
        for r in extra.get(group,{}).values():
            require(r.get('sources') and set(r['sources'])<=lib['sources'].keys() and
                    all(number(r[k]) and r[k]>0 for k in fields),'missing hardware data')
            if group=='threads':
                require('medium'in r['clearance_mm'] and all(number(v)and v>r['nominal_mm']for v in r['clearance_mm'].values()),
                        'invalid clearance diameter')
            else:
                require(r['thread']in lib['threads'] and r['min_depth_mm']>=r['length_mm'],'insert drawing')
    return lib


def lookup(lib,thread=None,insert=None,series='medium'):
    """Nominal dimensions. An insert is never selected by thread size alone."""
    a=lib['inserts'][insert] if insert else None
    if a and not thread:thread=a['thread']
    b=lib['threads'][thread]
    require(series in b['clearance_mm'],'unknown clearance series')
    data=dict(thread=thread,nominal_mm=b['nominal_mm'],pitch_mm=b['pitch_mm'],series=series,
              clearance_mm=b['clearance_mm'][series],sources=list(b['sources']))
    if a:
        data.update(insert=insert,pilot_mm=a['pilot_mm'],min_depth_mm=a['min_depth_mm'],min_wall_mm=a['min_wall_mm'],
                    minimum_concentric_boss_mm=round(a['pilot_mm']+2*a['min_wall_mm'],6),thread_matches=thread==a['thread'])
        data['sources']+=a['sources']
    return data


def shaft_limits(lib,nominal,fit):
    require(number(nominal)and fit in ('H7/g6','H7/h6'),'unsupported shaft class')
    grade=fit.split('/')[1]
    for r in lib['limits']:
        if r['over_mm']<nominal<=r['through_mm']:
            limits=lambda k:[round(nominal+x,7)for x in r[k]]
            return dict(nominal_mm=nominal,fit=fit,hole_mm=limits('H7'),shaft_mm=limits(grade),
                        clearance_mm=[round(r['H7'][i]-r[grade][1-i],7)for i in (0,1)],sources=r['sources'])
    raise ValueError('nominal diameter outside catalogue')


def positive(v):
    x=span(v)
    require(x[0]>0,'positive dimension required')
    return x


def hardware(data,lib,check):
    """Check only explicitly selected hardware. Missing dimensional limits stay open."""
    out={}
    def result(code,fail,need,values):
        check(code,'blocked' if fail else 'unknown' if need else 'pass',
              '、'.join(fail+need) or '声明的尺寸区间满足选定图纸要求。',**values)
    def contains(actual,allow):
        lo,hi=positive(actual)
        return allow[0]-EPS<=lo and hi<=allow[1]+EPS
    if 'fit'in data:
        f=data['fit']
        ref=out['fit']=shaft_limits(lib,f['nominal_mm'],f['class'])
        fail=[];need=[]
        for k in ('hole_mm','shaft_mm'):
            if k not in f:need.append('补充'+k+'的成品区间')
            elif not contains(f[k],ref[k]):fail.append(k+'超出所选配合带')
        result('fit',fail,need,ref)
    if 'thread'in data or 'insert'in data:
        ref=out['fastener']=lookup(lib,data.get('thread'),data.get('insert'),data.get('series','medium'))
        fail=[];need=[]
        if 'pitch_mm'not in data:need.append('复核实物螺距')
        elif not contains(data['pitch_mm'],[ref['pitch_mm']]*2):fail.append('螺距不符')
        if data.get('through') or 'clearance_hole_mm'in data:
            if 'clearance_hole_mm'not in data:need.append('核对螺钉通孔')
            elif positive(data['clearance_hole_mm'])[0]+EPS<ref['clearance_mm']:fail.append('低于所选通孔系列的设计目标')
        if not ref.get('thread_matches',True):fail.append('螺钉与嵌件型号不符')
        result('thread',fail,need,ref)
    if 'insert'in data:
        fail=[];need=[]
        if 'depth_mm'not in data:need.append('补充座孔深度')
        elif positive(data['depth_mm'])[0]+EPS<ref['min_depth_mm']:fail.append('嵌件座孔深度不足')
        if 'pilot_mm'not in data:need.append('补充成品底孔直径')
        else:
            target=ref['pilot_mm']
            if 'qualified_pilot_mm' in data and data.get('qualification_id'):
                window=positive(data['qualified_pilot_mm'])
                require(window[0]<=target<=window[1],'qualified interval must include the drawing target')
                if not contains(data['pilot_mm'],window):fail.append('底孔超出已验证范围')
            else:need.append('图纸只给标称孔径，补同工艺试装范围和依据')
        if data.get('thermoplastic') is not True:need.append('核实材料与嵌件工艺')
        if data.get('thermoplastic') is False:fail.append('不适用于热塑材料热熔工艺')
        result('insert',fail,need,ref)
    if 'boss_od_mm'in data or 'insert'in data:
        floor=max(positive(data['required_wall_mm'])[1]if 'required_wall_mm'in data else 0,
                  out.get('fastener',{}).get('min_wall_mm',0))
        fail=[];need=[];values=out['boss']=dict(required_wall_mm=floor or None)
        if not floor:need.append('补充柱座最小壁厚依据')
        if not {'pilot_mm','boss_od_mm','eccentricity_mm'}<=data.keys():need.append('补充孔、柱座外径与偏心区间')
        else:
            D=positive(data['boss_od_mm'])[0];d=positive(data['pilot_mm'])[1];e=span(data['eccentricity_mm'])[1]
            wall=(D-d)/2-e
            values.update(net_wall_mm=round(wall,7),min_boss_od_mm=round(d+2*(floor+e),7) if floor else None)
            if wall<=0 or wall+EPS<floor:fail.append('偏心后净壁厚不足')
        result('boss',fail,need,values)
    require(out,'missing selected hardware dimensions')
    return out
