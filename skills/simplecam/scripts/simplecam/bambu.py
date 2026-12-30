"""Offline Bambu Studio payload checks. Semantics limited to the marked print region."""
import math
import re
from collections import Counter
from .common import require,number

THERMAL=re.compile(r'^\s*(M104|M109|M140|M190)\s+[SR]([-+.\d]+)\b',re.M)
WORDS=re.compile(r'([XYZEFIJP])([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+))')
FEATURES={'Inner wall','Outer wall','Overhang wall','Gap infill','Floating vertical shell',
          'Sparse infill','Internal solid infill','Bridge','Bottom surface','Top surface'}
AUX={'Brim','Skirt','Support','Support interface','Support transition','Raft','Prime tower'}
MARKERS={'M204','M106','M73','M624','M625','M622.1','M622','M623','M991','M971','M1004',
         'M981','M1003','M400','M639','M142','M1002'}


def arc_extrema(x,y,u,v,i,j,ccw):
    """Absolute XY endpoints, relative center offsets. Include every cardinal point on the sweep."""
    cx=x+i;cy=y+j
    r=math.hypot(i,j);end=math.hypot(u-cx,v-cy)
    require(r>0 and abs(r-end)<=.005,'arc radius mismatch')
    t0=math.atan2(y-cy,x-cx);t1=math.atan2(v-cy,u-cx)
    d=1 if ccw else -1
    sweep=(d*(t1-t0))%math.tau if (x,y)!=(u,v)else math.tau
    for k,(a,b) in enumerate(((r,0),(0,r),(-r,0),(0,-r))):
        if (d*(k*math.pi*.5-t0))%math.tau<=sweep+1.e-9:
            yield cx+a,cy+b


def bounds():
    return [[math.inf,math.inf],[-math.inf,-math.inf]]


def parse(data,machine,materials,preset,*,trace=None):
    """Read declared Bambu slice estimates and inspect model + auxiliary extrusion separately."""
    from .gcode_readback import compare,KEYS
    raw=data.decode('utf-8-sig')
    def only(tag):
        require(raw.count(tag)==1,'unrecognized Bambu block '+tag)
        return raw.index(tag)
    start=only('; MACHINE_START_GCODE_END')
    end=only('; EXECUTABLE_BLOCK_END')
    cfg_start=only('; CONFIG_BLOCK_START')
    cfg_end=only('; CONFIG_BLOCK_END')
    code=only('; EXECUTABLE_BLOCK_START')
    require(cfg_start<cfg_end<code<start<end,'unexpected G-code boundary order')
    generator=re.search(r'^; (BambuStudio [\d.]+)\s*$',raw[:500],re.M)
    require(generator,'missing Bambu Studio version')
    gen=generator[1]
    errors=set();conflicts=set();fields={}
    for line in raw[:cfg_end].splitlines():
        if not line.startswith('; '):continue
        chunks=re.split(r'\s*[=:]\s*',line[2:],maxsplit=1)
        if len(chunks)!=2:continue
        k,v=chunks
        if k in KEYS|{'total filament weight [g]','total filament length [mm]','print_settings_id',
                      'filament_settings_id','enable_support','support_type','support_style','bed_exclude_area',
                      'nozzle_temperature_initial_layer','textured_plate_temp_initial_layer'}:
            if k in fields and fields[k]!=v:conflicts.add(k)
            fields[k]=v[:256]
    issues=compare(fields,machine,materials,preset)
    if not preset.get('generator'):issues['missing'].append('generator')
    elif preset['generator']!=gen:issues['mismatch'].append('generator')
    for k in ('print_settings_id','printer_settings_id','filament_settings_id','support_type','support_style'):
        if k in preset:
            if k not in fields:issues['missing'].append(k)
            elif fields[k].strip('"')!=preset[k]:issues['mismatch'].append(k)
    if 'support' in preset and fields.get('enable_support')!=str(int(preset['support'])):
        issues['mismatch'].append('support')
    if len(materials)!=1:errors.add('material mapping')
    if fields.get('bed_exclude_area','').strip():errors.add('excluded regions')
    temps={}
    for cmd,v in THERMAL.findall(raw[code:start]):
        temps['nozzle_c' if cmd in ('M104','M109')else 'bed_c']=float(v)
    first_temps=dict(temps)
    def check_temperature(first):
        for key in ('bed_c','nozzle_c'):
            want=preset.get('initial_'+key,preset.get(key)) if first else preset.get(key)
            if not number(want) or key not in temps:errors.add('missing target '+key)
            elif abs(want-temps[key])>1.e-5 and 'target '+key not in issues['mismatch']:
                issues['mismatch'].append('target '+key)
    mass=fields.get('total filament weight [g]','')
    timing=re.search(r'; total estimated time:\s*([0-9dhms ]+)',raw[:1100])
    seconds=sum(int(n)*{'d':86400,'h':3600,'m':60,'s':1}[unit] for n,unit in
                re.findall(r'(\d+)([dhms])',timing[1])) if timing else None
    mass=float(mass) if mass.replace('.','',1).isdigit() else None
    if not number(mass) or mass<=0 or not seconds:errors.add('time or mass missing')
    x=y=z=None
    count=arcs=nlayers=0;xy_e=0.;feature='';obj=None
    hints=set();stats=Counter();objects={};sheets={};conditions=set()
    volume=machine.get('build_mm')
    if not volume:errors.add('build_mm')
    first=None;first_model=None;hits=[]
    lo=[math.inf]*3;hi=[-math.inf]*3
    active_z=None;last_z=0
    base_line=raw.count('\n',0,start)+1
    tail=raw[start:end].split('; FEATURE: Custom')
    require(len(tail)==2 and '; filament end gcode' in tail[-1],'missing or repeated Bambu end marker')
    conditional=0
    width=None
    for n,line in enumerate(tail[0].splitlines(),base_line):
        line=line.strip()
        if not line:continue
        if line.startswith(';'):
            if line.startswith('; FEATURE: '):
                feature=line[11:].strip()
                if feature not in FEATURES and feature not in AUX:errors.add('unrecognized feature')
            elif line=='; CHANGE_LAYER':
                nlayers+=1
                active_z=None
            elif line.startswith('; Z_HEIGHT:'):
                active_z=float(line[11:])
                if not number(active_z) or active_z<=last_z:errors.add('layer order')
                last_z=active_z
            elif line.startswith('; OBJECT_ID:'):obj=line[12:].strip()
            elif trace is not None and line.startswith('; LINE_WIDTH:'):
                width=float(line[13:])
            continue
        line=line.partition(';')[0].strip()
        op,_,tailwords=line.partition(' ')
        if op in ('G90','M83','G21','G17'):
            hints.add(op);continue
        if op in MARKERS:
            if op=='M622':conditional+=1
            if op=='M623':conditional-=1
            if conditional<0:errors.add('unbalanced conditions')
            continue
        if op in ('M104','M109','M140','M190'):
            h=THERMAL.match(line)
            if not h:errors.add('thermal command')
            else:temps['nozzle_c' if op in ('M104','M109')else 'bed_c']=float(h[2])
            continue
        if op not in ('G0','G1','G2','G3'):
            errors.add('unsupported command '+op[:18]);continue
        if conditional:errors.add('conditional motion')
        if not {'G90','M83','G21'}<=hints:errors.add('unknown motion mode')
        words=WORDS.findall(tailwords)
        args={k:float(v)for k,v in words}
        if len(args)!=len(words) or sum(1+len(v)for _,v in words)!=len(tailwords.replace(' ','')):
            errors.add('unsupported motion syntax')
        require(all(math.isfinite(v)for v in args.values()),'non-finite motion')
        u,v,w=x,y,z
        x=args.get('X',u);y=args.get('Y',v);z=args.get('Z',w)
        arc=op in ('G2','G3')
        if not arc and any(k in args for k in 'IJP'):errors.add('extended linear move')
        e=args.get('E',0.)
        if e<=0 or not (arc or 'X'in args or 'Y'in args):continue
        if None in (x,y,z,u,v,w,active_z):
            errors.add('missing deposition start');continue
        if abs(z-active_z)>.0011 or abs(z-w)>.0011:errors.add('deposition Z')
        if feature not in FEATURES and feature not in AUX:errors.add('unknown role')
        if not arc and (u,v)==(x,y):continue
        if arc:
            if 'P'in args or 'Z'in args or not ('I'in args or 'J'in args):errors.add('extended arc')
            arcs+=1
        count+=1;xy_e+=e;stats[feature]+=1
        sheet=sheets.get(z)
        if not sheet:
            sheet=sheets[z]=dict(z_mm=z,segments=0,bounds_mm=bounds(),model=0,support=0)
            if first is None:first=sheet
        if (z==first['z_mm'],tuple(sorted(temps.items())))not in conditions:
            check_temperature(z==first['z_mm'])
            conditions.add((z==first['z_mm'],tuple(sorted(temps.items()))))
        sheet['segments']+=1
        if feature in FEATURES:
            sheet['model']+=1
            if not first_model:first_model=z
            if obj is not None:
                if obj not in objects:objects[obj]=dict(start_z_mm=z,end_z_mm=z,segments=0)
                objects[obj]['end_z_mm']=z
                objects[obj]['segments']+=1
        elif feature.startswith('Support'):sheet['support']+=1
        a,b=sheet['bounds_mm']
        pts=[(u,v),(x,y)]
        if arc:pts.extend(arc_extrema(u,v,x,y,args.get('I',0),args.get('J',0),op=='G3'))
        if trace is not None and (feature in FEATURES or feature.startswith('Support')):
            trace.add(obj,z,feature,n,width,u,v,x,y,
                      (args.get('I',0),args.get('J',0),op=='G3') if arc else None)
        for px,py in pts:
            if px<a[0]:a[0]=px
            if py<a[1]:a[1]=py
            if px>b[0]:b[0]=px
            if py>b[1]:b[1]=py
            if volume and len(hits)<5 and (min(px,py,z)<-1.e-5 or px>volume[0]+1.e-5 or py>volume[1]+1.e-5 or z>volume[2]+1.e-5):
                hits.append(dict(line=n,xyz_mm=[px,py,z]))
    if conditional:errors.add('unbalanced conditions')
    if not first or not first_model:errors.add('missing model deposition')
    if sheets:
        lo=[min(q['bounds_mm'][0][i]for q in sheets.values()) for i in (0,1)]+[min(sheets)]
        hi=[max(q['bounds_mm'][1][i]for q in sheets.values()) for i in (0,1)]+[max(sheets)]
        zs=list(sheets)
        if not number(preset.get('initial_layer_mm')) or abs(zs[0]-preset['initial_layer_mm'])>.001:
            errors.add('initial layer')
        h=machine.get('layer_mm')
        model_z=[k for k,t in sheets.items() if t['model']]
        if not h or any(abs(b-a-h)>.001 for a,b in zip(model_z,model_z[1:])):errors.add('variable model layer height')
        if any(not t['model'] and t['support']!=t['segments'] for t in sheets.values()):errors.add('non-model layer type')
    if len(sheets)!=nlayers or str(nlayers)!=fields.get('total layer number'):errors.add('layer count')
    require(math.isfinite(xy_e),'non-finite extrusion')
    return dict(generator=gen,observed=fields,issues=issues,segments=count,first_layer=first,layers=len(sheets),
                bounds_mm=[lo,hi] if count else None,positive_xy_extrusion_mm=round(xy_e,5),
                out_of_bed=hits,conflicting_fields=sorted(conflicts),unverified=sorted(errors),
                first_model_z_mm=first_model,first_targets=first_temps,objects=objects,arc_segments=arcs,
                features=dict(stats),mass_g=mass,seconds=seconds,support_layers=sum(t['support']>0 for t in sheets.values()),
                model_layers=sum(t['model']>0 for t in sheets.values()),
                layer_data=list(sheets.values()),scope='Marked model and auxiliary deposition. Start/end macros and travel clearance not simulated.')
