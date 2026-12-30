"""Executable two-part CAD handshake and negative cases. No robot inputs."""
from copy import deepcopy
from pathlib import Path
import sys,tempfile,unittest,subprocess,json
import build123d as bd
ROOT=Path(__file__).resolve().parents[1]
S=ROOT/'skills/simplecam/scripts'
sys.path.insert(0,str(S))
from simplecam import intent,channels
from simplecam.common import read,save,sha,require
from simplecam.sections import probe
from simplecam.iteration import geometry_delta

class Handoff(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.d=Path(t.name)
        self.job=self.d/'job'
        c=self.c=read(ROOT/'examples/fixture/concept.json')
        c['design']=dict(origin='owner')
        p=c['parts'][0]
        stock=self.d/'pin.step'
        bd.export_step(bd.Cylinder(2.5,12),stock)
        p.update(intent.reference(stock))
        for part in c['parts']:part['matrix_mm']=[[int(i==j)for i in range(4)]for j in range(4)]
        f=c['fits'][0]
        f['features']=[dict(part=k,center=[0,0,0],axis='Z',span='X',hole=h,mm=x)
                      for k,h,x in [('sleeve',True,4.8),('pin',False,5)]]
    def export(self,order,job):
        self.assertEqual(read(job/'design.intent.json'),order)
        hole=order['parameters'][0]['value_mm']
        s=bd.Box(12,12,8)-bd.Cylinder(hole/2,10)
        f=job/'sleeve.step';bd.export_step(s,f)
        source=job/'recipe.json';save(source,dict(size=[12,12,8],hole_mm=hole))
        return {'sleeve':dict(step=intent.reference(f),native=intent.reference(source))}
    def build(self):
        return intent.build(intent.propose_dimensions(self.c),self.job,self.export)
    def test_preflight_refuses_to_build_tight_fit(self):
        with self.assertRaisesRegex(ValueError,'preflight'):
            intent.build(self.c,self.job,lambda *_:self.fail('must block before CAD'))
        self.assertFalse((self.job/'case.json').exists())
        self.assertEqual(read(self.job/'preflight.json')['edits']['assignments'][0]['new_mm'],5.375)
    def test_roundtrip_and_section(self):
        c=self.build()
        self.assertEqual(self.c['fits'][0]['values_mm'][0],4.8)
        doc,rec=intent.verify(c,self.job)
        self.assertEqual(doc['parameters'][0]['value_mm'],5.375)
        self.assertEqual(rec['mode'],'generated')
        ctx=dict(root=self.job,parts={r['id']:r for r in c['parts']})
        self.assertEqual(list(probe(c,ctx))[0]['status'],'pass')
        res=subprocess.check_output([sys.executable,'-B',str(S/'simplecam_cli.py'),'verify-intent',str(self.job/'case.json')])
        self.assertEqual(json.loads(res)['design_sha256'],doc['design_sha256'])
    def test_partial_or_replaced_evidence(self):
        c=self.build()
        for fn in ['sleeve.step','recipe.json','design.intent.json','cad.intent.json']:
            f=self.job/fn
            b=f.read_bytes()
            f.write_bytes(b+b' ')
            with self.assertRaises(ValueError):intent.verify(c,self.job)
            f.write_bytes(b)
        bad=deepcopy(c);bad['fits'][0]['max_mm']+=.1
        self.assertFalse(intent.analyze(bad,dict(root=self.job))['verified'])
        bad=deepcopy(c);bad['parts'][1]['rotation'][0][0]=-1
        with self.assertRaises(ValueError):intent.verify(bad,self.job)
    def test_locked_dimensions_and_drift(self):
        c=self.c
        c['fits'][0]['parameter']['part']='pin'
        with self.assertRaises(ValueError):intent.draft(c)
        c['fits'][0]['parameter']['part']='sleeve'
        a=intent.propose_dimensions(c)
        def drift(order,folder):
            result=self.export(order,folder)
            save(folder/'design.intent.json',dict(order,intent='override'))
            return result
        with self.assertRaises(ValueError):intent.build(a,self.job,drift)
        with self.assertRaises(ValueError):intent.build(a,self.d/'missing',lambda *_:{})
    def test_overrun_or_trapped_support(self):
        for i,values in enumerate([dict(bounds_mm=[400,1,1]),dict(support_removable=False)]):
            a=intent.propose_dimensions(self.c)
            a['parts'][1].update(values)
            with self.assertRaisesRegex(ValueError,'preflight'):intent.build(a,self.d/str(i),self.export)
    def test_repeated_feature_and_missing_constraint(self):
        a=deepcopy(self.c)
        a['fits'].append(dict(a['fits'][0],id='other',values_mm=[4.95,5]))
        with self.assertRaises(ValueError):intent.draft(a)
        self.c['fits'][0].pop('max_mm')
        self.assertEqual(intent.draft(self.c)['open_items'][0]['missing'],'max_mm')
        with self.assertRaises(ValueError):intent.propose_dimensions(self.c)
    def test_invalid_motion_and_phase(self):
        c=self.c
        ch=dict(id='p',fit='seat',source='owner',phase='insert',motion='m')
        c['design']['channels']=[ch]
        c['codesign']=dict(kinematics=dict(motions=[dict(id='m')]))
        with self.assertRaises(ValueError):intent.draft(c)
        ch['phase']='operate'
        c['fits'][0]['kind']='bond'
        with self.assertRaises(ValueError):intent.draft(c)
    def test_floor_grid(self):
        s=dict(id='s',depth_mm=8,tip_mm=7.9,back_mm=10,min_web_mm=1.7)
        g=dict(name='t',increment_mm=.1,max_remove_mm=.5,reserve_mm=.01,seats=[s])
        self.assertEqual(intent.depth_edit(g,.19)['delta_mm'],.2)
        self.assertEqual(intent.depth_edit(g,.02)['status'],'unchanged')
        g['seats'].append(dict(s,id='s2',min_web_mm=1.9))
        self.assertEqual(intent.depth_edit(g,.19)['status'],'no_feasible_depth')
        with self.assertRaises(ValueError):intent.depth_edit(g,-.1)
    def test_blind_void_and_protrusion(self):
        j=2;band=[-6,6];pt=[[0,0,0]]*2
        pin=bd.Cylinder(2,6)
        h=bd.Box(12,12,10)-bd.Cylinder(2.5,7)
        allowed=[channels.prism(j,pt,4.01,band)]
        def certify(z,p):
            void=channels.prism(j,pt,4.99,[-3.1,z])
            return channels.coverage(h,p,[void],allowed,j,band,('a','b'),dict(frames=[]),.1)
        self.assertAlmostEqual(certify(3.1,pin)['blocked_void_mm3'],0.)
        with self.assertRaisesRegex(ValueError,'declared void'):certify(3.7,pin)
        with self.assertRaisesRegex(ValueError,'no pin'):certify(3.1,pin.moved(bd.Location((6,0,0))))
    def test_scope_rejects_other_side(self):
        a=self.d/'a.step';b=self.d/'b.step'
        bd.export_step(bd.Box(8,8,8),a)
        bd.export_step(bd.Box(8,8,8)-bd.Cylinder(2,12),b)
        self.assertFalse(geometry_delta(a,b,dict(mode='remove',zone_mm=[[-3,-3,0],[3,3,5]]))['ok'])
    def test_axis_alignment_and_too_few_samples(self):
        kin=dict(frames=[{}],bound_method='total_variation')
        def bound(chain):
            channels.variation_bound(chain,kin,('housing','rod'),2,[[0]*3]*2,[0]*3,.3)
        with self.assertRaisesRegex(ValueError,'incomplete'):bound({})
        for kind,axis in [('revolute',[1,0,0]),('prismatic',[0,0,1])]:
            with self.assertRaises(ValueError):
                bound(dict(r=dict(parts=['rod'],ports=[],type=kind,parent=None,axis=axis)))
