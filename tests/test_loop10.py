from copy import deepcopy
from pathlib import Path
import unittest,sys,tempfile
import build123d as bd
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/simplecam/scripts'))
from simplecam import loop,coordination,intent
from simplecam.common import save,read

class Auto(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup);self.d=Path(t.name)
        c=read(ROOT/'examples/fixture/concept.json')
        p=self.d/'pin.step';bd.export_step(bd.Cylinder(2.5,12),p)
        c['parts'][0].update(intent.reference(p))
        for part in c['parts']:part['matrix_mm']=[[int(i==j) for i in range(4)] for j in range(4)]
        f=c['fits'][0]
        f['features']=[dict(part=k,center=[0,0,0],axis='Z',span='X',hole=h,mm=x)
                     for k,h,x in [('sleeve',True,4.8),('pin',False,5)]]
        f.pop('parameter')
        self.unbound=c
        self.row=dict(part='sleeve',owner='SolidCraft',complete=True,auto=True,name='bore',limits_mm=[4.6,5.6],
                      uses=[dict(fit='seat',feature='cut',datum='origin',surface='entry')])
        self.c=coordination.bind(c,[self.row])
    def export(self,order,d,wrong=False):
        a=order['parameters'][0]['value_mm']
        s=bd.Box(12,12,8)-bd.Cylinder((a if not wrong else 4.8)/2,10)
        f=d/'s.step';bd.export_step(s,f)
        save(d/'s.json',dict(bore=a))
        return dict(sleeve=dict(step=intent.reference(f),native=intent.reference(d/'s.json')))
    def test_route(self):
        self.assertEqual(loop.plan(self.unbound)['action'],'bind_parameters')
        c=deepcopy(self.c);c['fits'][0]['max_mm']=.1
        self.assertEqual(loop.plan(c)['action'],'revise_interface')
        c=deepcopy(self.c);c['fits'][0]['requires_profile']=True
        self.assertEqual(loop.plan(c)['action'],'verify_interface')
        c=deepcopy(self.c);c['dfma']['drivers'][0]['auto']=False
        self.assertEqual(loop.run(c,self.d/'manual',lambda *_:self.fail())['action'],'approval_required')
        self.assertEqual(loop.plan(self.c)['action'],'rebuild')
    def test_source(self):
        for kwargs in (dict(complete=False),dict(part='pin'),dict(uses=[]),dict(limits_mm=[5,6])):
            with self.assertRaises(ValueError):coordination.bind(self.unbound,[dict(self.row,**kwargs)])
        c=deepcopy(self.c)
        c['fits'].append(dict(c['fits'][0],id='other'))
        with self.assertRaises(ValueError):intent.draft(c)
    def test_impossible_use(self):
        c=deepcopy(self.unbound);c['fits'].append(dict(c['fits'][0],id='second',max_mm=1.3,min_mm=.7))
        row=dict(self.row,uses=self.row['uses']+[dict(self.row['uses'][0],fit='second',feature='other')])
        self.assertEqual(loop.plan(coordination.bind(c,[row]))['action'],'revise_interface')
    def test_record(self):
        d=self.d/'run'
        r=loop.run(self.c,d,self.export)
        self.assertEqual(r['status'],'verified_fit',r)
        self.assertEqual(r['cad_calls'],1)
        self.assertEqual(loop.search([d,d])['examples'][0]['fit'],'seat')
        self.assertEqual(loop.search([d],exclude_project=self.c['project'])['examples'],[])
        (d/'cad/s.step').write_bytes(b'new')
        with self.assertRaises(ValueError):loop.verified(d)
    def test_serialized_contact_window(self):
        # Geometry emits tuples. A JSON round trip stores identical arrays.
        self.c['issues']=[dict(question='insert',target='seat',code='contact.window',
             status='unknown',detail='path',action='review',contact=dict(window=[.25,.75]))]
        from unittest.mock import patch
        real=loop.plan
        def native(case,root):
            a=real(case,root)
            for r in a['preflight']['findings']:
                if r['code']=='contact.window':r['contact']=dict(window=tuple(r['contact']['window']))
            return a
        d=self.d/'contact'
        loop.run(self.c,d,self.export)
        with patch.object(loop,'plan',native):
            self.assertEqual(loop.verified(d)[0]['result'],'verified_fit')
    def test_field_record(self):
        d=self.d/'record'
        r=loop.run(self.c,d,self.export)
        c=read(d/'case.json')
        save(d/'sample.json',dict(test_only=True))
        trial=dict(report_sha256=r['report_sha256'],operator='fixture',sample_id='1',lot='test',
                   first_install=True,removable=False,prints=2,steps={p['id']:p['sha256'] for p in c['parts']},
                   evidence=intent.reference(d/'sample.json'))
        self.assertFalse(loop.search([d],observations={str(d):trial})['examples'][0]['trial']['removable'])
        trial['steps']['pin']='bad'
        with self.assertRaises(ValueError):loop.observation(d,trial)
    def test_bad_export(self):
        d=self.d/'bad'
        r=loop.run(self.c,d,lambda o,p:self.export(o,p,True))
        self.assertEqual(r['status'],'rejected')
        self.assertFalse(r['closed'])
        self.assertEqual(loop.verified(d)[0]['result'],'rejected')
    def test_unknown_is_not_a_pass(self):
        c=deepcopy(self.c)
        c['fits'][0]['max_mm']=.8
        c['issues']=[dict(code='sample.unknown',question='fit',target='seat',status='blocked',detail='unknown',action='test')]
        self.assertEqual(loop.run(c,self.d/'stop',lambda *_:self.fail())['cad_calls'],0)
