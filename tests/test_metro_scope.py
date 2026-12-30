"""Independent metrology-scope controls. Synthetic records only, no user geometry or presets."""
import sys,tempfile,unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import gauges,metrology
from simplecam.common import digest,save,sha
from simplecam.fits import interval

I=[[1,0,0],[0,1,0],[0,0,1]]
R=[[0,-1,0],[1,0,0],[0,0,1]]
PLACE=[[1,0,0,3],[0,0,-1,15],[0,1,0,7],[0,0,0,1]]

class MeterScope(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        preset=self.preset={'bed_type':'test-surface','support':False}
        profile=dict(model='bench',material='test-polymer',process='fdm',plate='test-surface',
                nozzle_mm=.5,layer_mm=.25,preset_sha256=digest(preset),slice_sha256='a'*64)
        dims=[dict(id=str(i)+d,part='two',index=i,kind='bore',axis='Z',direction=d,
                nominal_mm=7.,review_mm=1.) for i in range(2) for d in 'XY']
        dims.append(dict(id='span',part='two',kind='bore_pitch',axis='Y',direction='Y',
                nominal_mm=18.,review_mm=1.,ends=['0Y','1Y']))
        kit=gauges.seal(dict(schema='simplecam.gauges/1',units='mm',id='pair',profiles={'m':profile},
            specimens=['a','b','c'],measures=dims,tests=[dict(id='fit',series='pair',clearance_mm=.5)]))
        samples=[dict(id=k,mm={'0X':6.82,'0Y':7.,'1X':7.05,'1Y':7.,'span':25.2},
                      fits={'fit':'blocked'})for k in kit['specimens']]
        form=dict(schema='simplecam.measurements/1',kit_sha256=kit['kit_sha256'],state='complete',
            origin='simulation',profile='m',slice_sha256=profile['slice_sha256'],device_id='unit',
            lot='dry-A',conditioning='dry',run_id='bench-1',resolution_mm=.01,instrument='calliper',
            instrument_uncertainty_mm=.02,cooled=True,zeroed=True,as_printed=True,same_process=True,
            inside_checked=True,samples=samples)
        record=gauges.record(kit,form)
        save(self.root/'run.json',record)
        source=dict(file='run.json',sha256=sha(self.root/'run.json'))
        a=dict(id='plate',stock=False,rotation=I,material=profile['material'],
               planned_preset_sha256=digest(preset),planned_plate=profile['plate'])
        b=dict(id='axle',stock=False)
        pair=[dict(id='m'+str(i),kind='rotate',model='pair',parts=['plate','axle'],values_mm=[7.,6.5],
                 features=[dict(part=k,center=[0,i*18.,0],axis='Z',span='X',mm=d,hole=not j)
                           for j,(k,d)in enumerate([('plate',7.),('axle',6.5)])])for i in range(2)]
        chain=dict(id='two',kind='rotate',model='pitch',parts=['plate','axle'],uses=['m0','m1'],
                   values_mm=[7.,6.5],pitch_mm=18.)
        targets=[dict(fit=k,part='plate',kind=kind,nominal_mm=d,axis=axis,eligible=True,
                      profile='round',preset_sha256=digest(preset))for k,kind,d,axis in
                 [('m0','bore',7.,'Z'),('m1','bore',7.,'Z'),('two','bore_pitch',18.,'Y')]]
        self.c=dict(machine=dict(model=profile['model'],nozzle_mm=.5,layer_mm=.25,
                     tolerances={'printed':.1,'offset':.05}),parts=[a,b],fits=pair+[chain],
                     metrology=dict(owner='fixture designer',mode='simulation',records=[source],
                        targets=targets,scope_sha256=record['result']['scope_sha256']))
    def resolve(self,c=None):
        return metrology.resolve(self.c if c is None else c,self.root)
    def test_worst_direction_and_span(self):
        result=self.resolve()
        self.assertAlmostEqual(result['targets'][0]['observed_bound_mm'],.20)
        self.assertAlmostEqual(result['targets'][2]['observed_bound_mm'],.24)
        self.assertAlmostEqual(result['pairs'][0]['radial_delta_mm'],.12)
        table={v['id']:v for v in self.c['fits']}
        parts={v['id']:v for v in self.c['parts']}
        iv=interval(table['two'],parts,self.c['machine']['tolerances'],table,result)
        self.assertAlmostEqual(iv['low'],.5-.2-.2-.1-.14)
        self.assertAlmostEqual(iv['high'],.5+.2+.1)
        self.assertFalse(result['physical_release'])
    def test_warning_carry_through(self):
        ctx=dict(root=self.root);rows=[]
        metrology.attach(self.c,ctx,rows)
        self.assertTrue(ctx['gauging']['warnings'])
        self.assertTrue(any(x['code']=='calibration.fit_review' and x['status']!='pass' for x in rows))
    def test_scope_device_lot_and_mode(self):
        for key in ('lot','conditioning','device_id','plate','preset_sha256'):
            c=deepcopy(self.c)
            obj=c['parts'][0] if key in ('lot','conditioning')else c['machine']
            obj[key]='other'
            with self.assertRaises(ValueError,msg=key):self.resolve(c)
        for mode in ('matched_lot','process_scenario'):
            c=deepcopy(self.c);c['metrology']['mode']=mode
            with self.assertRaises(ValueError):self.resolve(c)
    def test_required_owner_and_round_declaration(self):
        for key in ('eligible','profile','kind','part','axis'):
            c=deepcopy(self.c);c['metrology']['targets'][0][key]=False if key=='eligible'else 'unexpected'
            with self.assertRaises((ValueError,KeyError)):self.resolve(c)
        self.c['metrology'].pop('owner')
        with self.assertRaisesRegex(ValueError,'owner'):self.resolve()
    def test_specialized_surfaces(self):
        for extra in ({'blind':True},{'ends_mm':[[0,0,0],[0,2,0]]},{'flats':'other'}):
            c=deepcopy(self.c)
            c['design']=dict(channels=[dict(fit='m0',**extra)])
            with self.assertRaises(ValueError):self.resolve(c)
        for field,val in [('kind','thread'),('hold',['plate']),('requires_profile',True)]:
            c=deepcopy(self.c);c['fits'][0][field]=val
            with self.assertRaises(ValueError):self.resolve(c)
    def test_pitch_requires_two_qualified_ends(self):
        self.c['metrology']['targets']=self.c['metrology']['targets'][-1:]
        for val in ({'part':'other'},{'hole':False},{'axis':'X'},{'center':[0.,16.,0.]}):
            c=deepcopy(self.c);c['fits'][1]['features'][0].update(val)
            with self.assertRaises(ValueError):self.resolve(c)
        for op in self.c['fits']:
            op['values_mm'][0]=6.9
            if op['model']=='pair':op['features'][0]['mm']=6.9
        with self.assertRaisesRegex(ValueError,'pitch diameter'):self.resolve()
    def test_assembly_then_layout_rotation(self):
        p=self.c['parts'][0]
        p.update(matrix_mm=PLACE,planned_layout_rotation=R)
        # The two axes are Y in the assembly, Z in CAD and Z in print.
        # An X separation becomes -Y in the row-vector plate transform.
        for i,op in enumerate(self.c['fits'][:2]):
            op['features'][0].update(axis='Y',center=[3+18*i,15,7])
        self.assertEqual(len(self.resolve()['targets']),3)
        p['planned_layout_rotation']=I
        with self.assertRaises(ValueError):self.resolve()
        p['planned_layout_rotation']=[[1,0,0],[0,-1,0],[0,0,1]]
        with self.assertRaises(ValueError):self.resolve()
    def test_built_target_version_binding(self):
        # Exercise file identities, not geometry generation. Records contain test bytes only.
        def ref(name):
            path=self.root/name
            path.write_bytes(name.encode())
            return dict(file=name,sha256=sha(path))
        p=self.c['parts'][0]
        p.update(ref('body.step'),matrix_mm=[a+[0] for a in I]+[[0,0,0,1]])
        member=dict(id=p['id'],source_sha256=p['sha256'],rotation=I,stl=ref('body.stl'))
        plate=dict(id='bed',parts=[member],preset=self.preset,input=ref('source.3mf'),
                   materials=[p['material']],slice=ref('out.gcode.3mf'))
        self.c['closure']=dict(slicing=dict(plates=[plate]))
        sig=digest({k:v for k,v in self.c.items() if k!='metrology'})
        for t in self.c['metrology']['targets']:
            t.update(case_sha256=sig,plate='bed',step_sha256=p['sha256'],
                     stl_sha256=member['stl']['sha256'],slice_sha256=plate['slice']['sha256'])
        self.assertEqual(len(self.resolve()['targets']),3)
        c=deepcopy(self.c);c['fits'][0]['features'][0]['center'][0]=5.
        with self.assertRaisesRegex(ValueError,'stale owner'):self.resolve(c)
        for f in ('body.step','body.stl','source.3mf','out.gcode.3mf'):
            path=self.root/f
            b=path.read_bytes();path.write_bytes(b+b' ')
            with self.assertRaises(ValueError,msg=f):self.resolve()
            path.write_bytes(b)
