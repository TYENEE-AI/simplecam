"""Pre-CAD synthesis and verified adoption rules. Purely synthetic stock and permissions."""
import math,sys,unittest,tempfile
from pathlib import Path
from copy import deepcopy
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'skills/simplecam/scripts'))
from simplecam import adapt,transmission as t,coordination,intent
from simplecam.common import digest,read,key_by_id

def fixture():
    c=read(root/'examples/fixture/concept.json')
    c['parts'][0]['sha256']='1'*64
    c['fits']=[]
    for k,y,a in [('dia',5,'Y'),('width',4,'X')]:
        f=dict(id=k,kind='locate',model='pair',min_mm=.05,max_mm=.70,parts=['sleeve','pin'],
               values_mm=[y+.54,y],requires_profile=True)
        f['features']=[dict(part=p,hole=i==0,axis='Z',span=a,mm=f['values_mm'][i],center=[0,0,0])
                       for i,p in enumerate(f['parts'])]
        c['fits'].append(f)
    c=coordination.bind(c,[dict(part='sleeve',owner='SolidCraft',complete=True,auto=True,name='gap',
         limits_mm=[4.31,4.55],uses=[dict(fit='width',feature='cut',surface='side',datum='center')])])
    c['dfma']['transmissions']=[dict(id='spin',motion='drive',hub='sleeve',shaft='pin::port',diameter_fit='dia',
        flat_fit='width',min_overlap_mm=3,end_float_mm=.3,increment_mm=.02,optimize='minimize_backlash',
        output_radius_mm=10,torque_Nmm=2)]
    return c

class Tests(unittest.TestCase):
    def setUp(self):
        self.c=fixture()
        self.cfg=self.c['dfma']
        self.q=self.cfg['transmissions'][0]
    def test_geometry(self):
        r=t.double_flat(5,4,4.54)
        self.assertAlmostEqual(r['backlash_deg'],24.200622,5)
        self.assertAlmostEqual(sum(r['stops_deg']),0.)
        self.assertEqual(t.double_flat(5,4,4)['backlash_deg'],0.)
        self.assertEqual(t.double_flat(5,4,5)['state'],'free_spin')
        self.assertEqual(t.double_flat(5,4,4,offset=.01)['state'],'flat_interference')
        self.assertEqual(t.double_flat(5,4,4.3,bore=5)['state'],'radial_interference')
        with self.assertRaises(ValueError):t.double_flat(5,5,4)
    def test_polygon(self):
        def square(x):return [[-x,-x],[x,-x],[x,x],[-x,x]]
        q=t.polygon(square(2),square(2.2))
        self.assertAlmostEqual(q['backlash_deg'],90-2*math.degrees(math.acos(1.1/math.sqrt(2))))
        self.assertEqual(len(q['contacts']),2)
        self.assertEqual(t.polygon(square(2),square(3))['state'],'free_spin')
        self.assertEqual(t.polygon(square(2),square(1))['state'],'interference')
        with self.assertRaises(ValueError):t.polygon(square(2),square(3)[::-1])
    def test_analytic_window(self):
        ctx=dict(parts=key_by_id(self.c['parts']),stage='plan',profile=self.c['machine'])
        row=t.analyze(self.c,ctx)['checks'][0]
        self.assertEqual(row['status'],'unknown')
        self.assertAlmostEqual(row['upper']['backlash_deg'],33.354936,5)
        self.assertEqual(row['cae_request']['owner'],'SimpleCAE')
        self.assertAlmostEqual(row['cae_request']['single_contact_N']*row['nominal']['lever_mm'],2)
        self.q['max_backlash_deg']=22
        row=t.analyze(self.c,ctx)['checks'][0]
        self.assertEqual(row['status'],'blocked')
        self.assertAlmostEqual(t.double_flat(4.95,3.95,row['allowed_flat_mm'][1]+.1)['backlash_deg'],22)
        ctx['gauging']={'costs':{'width':[.01]}}
        self.assertEqual(t.analyze(self.c,ctx)['proposals'],[])
    def test_no_owner_authorization(self):
        self.cfg['drivers'][0]['auto']=False
        self.assertIsNone(adapt.prepare(self.c)['candidate'])
        self.cfg['drivers'][0]['part']='pin'
        with self.assertRaises(ValueError):coordination.graph(self.c)
    def test_no_solution(self):
        self.q['max_backlash_deg']=15
        with tempfile.TemporaryDirectory()as tmp:
            r=adapt.run(self.c,Path(tmp)/'test',lambda *_:self.fail('unexpected CAD call'))
            self.assertEqual(r['cad_calls'],0)
            self.assertFalse(r['physical_release'])
    def test_mandatory_overlap(self):
        self.q.pop('end_float_mm')
        r=adapt.prepare(self.c)
        self.assertEqual(r['status'],'blocked')
        self.assertIsNone(r['candidate'])
    def test_owner_rebuild_stale_and_incomplete(self):
        before=deepcopy(self.c)
        j=adapt.prepare(self.c)
        self.assertEqual(j['status'],'rebuild')
        c=j['candidate']
        self.assertEqual(self.c,before)
        self.assertEqual(c['fits'][1]['values_mm'],[4.32,4])
        self.assertEqual(c['design']['pending_rebuild'],['sleeve'])
        self.assertNotEqual(intent.draft(c),intent.draft(self.c))
        self.assertEqual(adapt.prepare(c)['assignments'],[])
        r=dict(case_sha256=digest(c),stage='check',findings=[],transmissions=j['decisions'])
        r['report_sha256']=digest(r)
        self.assertEqual(adapt.verify_update(j,c,r)['status'],'unverified')
        r['findings'].append({'status':'pass'})
        with self.assertRaises(ValueError):adapt.verify_update(j,c,r)
    def test_joint_parameter_cannot_be_partially_changed(self):
        extra=deepcopy(self.c['fits'][1]);extra['id']='second'
        self.c['fits'].append(extra)
        self.cfg['drivers'][0]['uses'].append(dict(fit='second',feature='cut2',surface='side',datum='center'))
        self.assertFalse(adapt.prepare(self.c)['assignments'])
    def test_legacy_scope_cannot_smuggle_extension(self):
        from simplecam.common import save
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            save(d/'old.json',intent._draft(self.c,legacy=True))
            r=dict(schema='simplecam.export/1',work_order=intent.reference(d/'old.json'))
            save(d/'receipt.json',dict(r,receipt_sha256=digest(r)))
            self.c['closure']=dict(intent=dict(receipt=intent.reference(d/'receipt.json')))
            with self.assertRaisesRegex(ValueError,'legacy receipt'):intent.verify(self.c,d)
