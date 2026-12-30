"""Synthetic boundary and provenance checks. Never use these as printer evidence."""
import tempfile,unittest
from pathlib import Path
from copy import deepcopy
from test_transmission11 import fixture
from simplecam import transmission,loop,comparison,drive_plan,adapt
from simplecam.common import read,save,sha,key_by_id,digest

class Routes(unittest.TestCase):
    def setUp(self):
        self.c=fixture()
        self.q=self.c['dfma']['transmissions'][0]
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
    def test_known_shoulder(self):
        from unittest.mock import patch
        self.q.update(min_overlap_mm=2,end_float_mm=1.9)
        self.c['parts'][0]['interface']='fixture.json'
        ctx=dict(parts=key_by_id(self.c['parts']))
        port=dict(id='port',type='double_flat_output',diameter_mm=5,across_flats_mm=4,projection_mm=5.25,
                  collar_projection_mm=.25,collar_diameter_mm=9,axis=[0,0,1],origin_mm=[0,0,0],
                  source_sha256='1'*64,interface_sha256='2'*64)
        with patch('simplecam.drive_plan.ports_for',return_value=[port]):
            out=drive_plan.axial(self.c,ctx,self.q)
            self.assertEqual(out['status'],'blocked')
            self.assertAlmostEqual(out['upper_mm'],1.2)
            port['collar_diameter_mm']=5
            self.assertEqual(drive_plan.axial(self.c,ctx,self.q)['status'],'unknown')
            self.c['dfam']=dict(bindings={'q':'sleeve'},spec=dict(functions=[dict(id='q',box_mm=[[-4,-4,-3],[4,4,2]])]))
            self.q.update(envelope_mm=[[-5,-5,-10],[5,5,6]],envelope_mode='estimate')
            self.assertEqual(drive_plan.axial(self.c,ctx,self.q)['status'],'blocked')
    def test_dispatch(self):
        self.q.update(max_backlash_deg=22)
        r=loop.plan(self.c)
        self.assertEqual(r['action'],'rebuild')
        self.assertEqual(r['job']['assignments'][0]['new_mm'],4.32)
        t=key_by_id(r['preflight']['obligations']['requests'])['load/torque/spin']
        self.assertEqual(t['owner'],'SimpleCAE')
        self.assertTrue(t['evidence']['estimate']['single_contact_N']>0)
        self.q.update(max_backlash_deg=15)
        self.assertEqual(loop.plan(self.c)['action'],'revise_interface')
        self.q.update(max_backlash_deg=90,max_rim_travel_mm=1)
        self.assertIsNone(loop.plan(self.c)['candidate'])
    def test_repeated_drive_reason(self):
        from simplecam import intent
        self.q['max_backlash_deg']=22
        screen=intent.preflight(self.c)
        op=dict(status='blocked',drive_status='blocked',transmission='spin')
        phases=dict(operate=op,withdraw=dict(status='unknown'))
        screen['states']=dict(checks=[dict(id='service',phases=phases)])
        for code in ('dfma.phases','states.operate'):
            screen['findings'].append(dict(code=code,target='service',status='blocked'))
        self.assertEqual(adapt._compile(self.c,self.d,'transmissions',screen)['status'],'rebuild')
        for part in ('travel','work_faces'):
            op[part]=dict(status='blocked')
            self.assertIsNone(adapt._compile(self.c,self.d,'transmissions',screen)['candidate'])
            del op[part]
        phases['withdraw']['status']='blocked'
        self.assertIsNone(adapt._compile(self.c,self.d,'transmissions',screen)['candidate'])
    def test_changed_basis(self):
        a=dict(findings=[])
        def motion(h):return dict(motions=[dict(id='m',input_sha256=h,pairs=[dict(parts=['x','y'],residual_mm=1)])])
        self.assertEqual(comparison.compare(a,a,motion('r1'),motion('r2'))['counts'],{'changed_basis':1})
        r=dict(code='fit.margin',target='socket',status='blocked')
        b=dict(findings=[dict(r,code='fit.budget',status='pass')],changes=dict(history=[
            dict(code='fit.margin',target='socket',disposition='defect_removed')]))
        self.assertEqual(comparison.compare(dict(findings=[r]),b)['counts'],dict(improved=1,new_coverage=1))
    def test_numeric(self):
        e=dict(code='a',target='t',status='warning')
        r=dict(findings=[e]);s=dict(findings=[dict(e,code='b')])
        def travel(v,angle=360):
            return dict(motions=[dict(id='a',range=[0,angle],pairs=[dict(parts=['a','b'],residual_mm=v)])])
        q=comparison.compare(r,s,travel(-.03),travel(-.14))
        self.assertEqual(q['counts'],dict(lost_evidence=1,new_coverage=1,margin_loss=1))
        self.assertEqual(comparison.compare(r,r,travel(1),travel(.1,20))['counts'],dict(changed_basis=1))
    def attach(self,c,run,angle=20,width=4.54):
        def put(k,v):
            p=self.d/k;save(p,v);return dict(file=str(p),sha256=sha(p))
        c['machine'].update(device_id='a',plate='b',preset_sha256='1'*64)
        pin,hub=c['parts']
        pin.update(put('stock.step',1),instance_id='motor-08')
        hub.update(put(f'{width}.step',width),lot='z',conditioning='dry')
        c['fits'][1]['values_mm'][0]=c['fits'][1]['features'][0]['mm']=width
        proof=drive_plan.trial_scope(c,'spin')
        doc=dict(schema='simplecam.flat-trial/1',origin='observed',operator='synthetic',date='synthetic',
                instrument='synthetic',run_id=run,as_printed=True,cooled=True,scope_sha256=proof['scope_sha256'],
                coupon={k:hub[k] for k in ('file','sha256')},retries=1,uncertainty_mm=.01,
                samples=[dict(id=str(i),opening_mm=[width-.105,width],bore_mm=[5.54,5.54],
                     outcome='smooth',backlash_deg=angle)for i in range(3)])
        c['drive_trials']={'spin':put(run+'.json',doc)}
        return put(run+'-case.json',c)
    def test_observation(self):
        self.attach(self.c,'one')
        res=loop.plan(self.c)
        self.assertEqual(res['action'],'rebuild')
        self.assertNotIn('drive_trials',res['candidate'])
        self.assertEqual(res['job']['assignments'][0]['new_mm'],4.32)
        for field,v in [('lot','B'),('rotation',[[0,1,0],[-1,0,0],[0,0,1]]),('material','ABS'),('instance_id','other')]:
            c=deepcopy(self.c)
            c['parts'][int(field!='instance_id')][field]=v
            self.assertIsNone(loop.plan(c)['candidate'])
        (self.d/'one.json').write_text('{}')
        self.assertIsNone(loop.plan(self.c)['candidate'])
    def test_repeat(self):
        self.q.update(max_backlash_deg=22)
        a=self.attach(self.c,'a',25)
        self.assertIsNone(loop.plan(self.c)['candidate'])
        b=self.attach(self.c,'b',20,4.32)
        h=self.attach(self.c,'h',21,4.32)
        doc=dict(schema='simplecam.drive-series/1',original=a,candidate=b,holdout=h,drive='spin')
        p=self.d/'study.json';save(p,doc)
        self.assertEqual(drive_plan.campaign(p)['independent_change_deg'],-4)
        save(p,dict(doc,holdout=b))
        with self.assertRaises(ValueError):drive_plan.campaign(p)
