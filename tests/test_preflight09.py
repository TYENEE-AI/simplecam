"""Pre-CAD gate, geometry proxy and receipt controls isolated from production cases."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys,types,unittest
import build123d as bd

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'skills/simplecam/scripts'))
from simplecam import intent,review,gauges
from simplecam.common import digest,save,read,sha,item,key_by_id


class BeforeCAD(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        def box(name,x,y):
            return dict(id=name,stock=False,material='PETG',geometry='box',bounds_mm=[10]*3,
                        aabb_mm=[[x,y,0],[x+10,y+10,10]],
                        matrix_mm=[[1,0,0,x+5],[0,1,0,y+5],[0,0,1,5],[0,0,0,1]])
        self.c=dict(schema='simplecam.case/1',project='block',revision='A',intent='insert',
                    machine=dict(model='P2S',nozzle_mm=.4,layer_mm=.2),
                    parts=[box('base',0,20),box('slide',12,0)],design=dict(origin='owner'),
                    assembly=dict(moves=[
                        dict(method='base',ids=['base'],waypoints_mm={'base':[[0]*3,[0]*3]}),
                        dict(method='rigid',ids=['slide'],waypoints_mm={'slide':[[-30,0,0],[0]*3]})]))
        self.job=self.root/'job'

    def plan(self,case,name='plan',previous=None):
        src=self.root/'case.json'
        save(src,case)
        r=review.evaluate(src,self.root/name,'plan',previous=previous)
        return r

    def export(self,order,job):
        self.assertEqual(read(job/'design.intent.json'),order)
        self.assertEqual(read(job/'preflight.json')['design_sha256'],order['design_sha256'])
        output={}
        for p in order['instances']:
            if p['stock']:continue
            step=job/(p['id']+'.step')
            native=job/(p['id']+'.json')
            bd.export_step(bd.Box(*p['bounds_mm']),step)
            save(native,p)
            output[p['id']]=dict(step=intent.reference(step),native=intent.reference(native))
        return output

    def refusal(self,*args,**kw):
        self.fail('CAD callback must not run')

    def compare(self,c,expected,previous=None):
        r=self.plan(c,previous=previous)
        s=intent.preflight(c,root=self.root,previous=previous)
        self.assertEqual(s['findings'],r['findings'])
        self.assertEqual(s['edits'],r['edits'])
        self.assertEqual(s['design_sha256'],read(self.root/'plan/design.intent.json')['design_sha256'])
        blocked={i['code'] for i in s['findings'] if i['status']=='blocked'}
        self.assertIn(expected,blocked)
        job=self.root/expected
        with self.assertRaisesRegex(ValueError,'preflight'):
            intent.build(c,job,self.refusal,root=self.root,previous=previous)
        self.assertEqual(digest(s),digest(read(job/'preflight.json')))
        self.assertFalse((job/'case.json').exists())
        return s

    def test_all_known_vetoes_reach_export_boundary(self):
        c=deepcopy(self.c)
        c['parts'][0]['aabb_mm']=[[0]*3,[10]*3]
        c['parts'][0]['matrix_mm'][1][-1]=5
        result=self.compare(c,'path.collision')
        contact=next(x['contact'] for x in result['findings'] if x['code']=='path.collision')
        self.assertAlmostEqual(contact['witness']['t'],.6)
        c=deepcopy(self.c)
        c['assembly']['precedes']=[[1,2],[2,1]]
        self.compare(c,'order.cycle')
        c=deepcopy(self.c)
        c['parts'][0].update(bounds_mm=[400,10,10])
        self.compare(c,'design.envelope')
        c=deepcopy(self.c)
        c['issues']=[item('operate','base','blocked','external.load','load','resolve')]
        self.compare(c,'external.load')
        c=deepcopy(self.c)
        c['assembly']['motions']=[dict(id='test',clearance_mm=0)]
        self.compare(c,'motion.gap')

    def test_proxy_overlap_with_unknown_shape_is_not_a_box_collision(self):
        self.c['parts'][0].pop('geometry')
        self.c['parts'][0]['aabb_mm']=[[0]*3,[10]*3]
        p=intent.preflight(self.c)
        self.assertIn('unknown',[r['status'] for r in p['findings'] if r['code']=='path.collision'])

    def test_previous_and_approved_plan(self):
        old=self.plan(self.c,'old')
        prev=self.root/'old/report.json'
        c=dict(self.c,revision='B',intent='different goal')
        self.compare(c,'revision.intent',previous=prev)
        with self.assertRaisesRegex(ValueError,'planning report'):
            intent.build(c,self.root/'bad',self.refusal,plan=prev)
        c=intent.build(self.c,self.job,self.export,plan=prev)
        screen=read(self.job/'preflight.json')
        self.assertEqual(old['report_sha256'],screen['plan_sha256'])
        plan,rec=intent.verify(c,self.job)
        self.assertEqual((plan['schema'],rec['schema']),('simplecam.design/2','simplecam.export/2'))
        self.assertEqual(rec['phase'],'before_export')
        self.assertEqual(rec['preflight']['sha256'],sha(self.job/'preflight.json'))
        self.assertIn('path.sweep',[r['code'] for r in screen['findings']])

    def test_prior_locked_inventory_stops_export(self):
        p=self.c['parts'][0]
        p.update(stock=True,sku='A',sha256='a'*64)
        self.plan(self.c,'old')
        p.update(sku='B')
        self.compare(self.c,'revision.lock',previous=self.root/'old/report.json')

    def test_source_free_legacy_concept(self):
        self.c['parts'][0]['stock']=True
        self.assertIn('intent.stock',[f['code']for f in self.plan(self.c)['findings']])
        self.assertFalse((self.root/'plan/design.intent.json').exists())
        self.c.pop('design')
        self.assertIn('design.pending',[f['code']for f in self.plan(self.c)['findings']])
        with self.assertRaisesRegex(ValueError,'pinned'):
            intent.build(self.c,self.job,self.refusal)

    def test_draft_bound_inputs_and_receipt_corruption(self):
        c=intent.build(self.c,self.job,self.export)
        for patch_ in [dict(bounds_mm=[10,11,10]),dict(geometry='unknown'),
                       dict(aabb_mm=[[0,0,0],[10,10,10]]),dict(requires_tool=True)]:
            bad=deepcopy(c)
            bad['parts'][0].update(patch_)
            with self.assertRaisesRegex(ValueError,'stale design'):
                intent.verify(bad,self.job)
        for extra in [dict(issues=[dict(status='blocked')]),dict(dfam={}),
                      dict(assembly=dict(c['assembly'],supplied=[['base']]))]:
            with self.assertRaisesRegex(ValueError,'stale design'):
                intent.verify(dict(c,**extra),self.job)
        bad=deepcopy(c)
        bad['closure']['intent'].pop('design_sha256')
        with self.assertRaises(ValueError):intent.verify(bad,self.job)
        path=self.job/'preflight.json'
        save(path,dict(read(path),findings=[]))
        with self.assertRaisesRegex(ValueError,'changed evidence'):
            intent.verify(c,self.job)

    def test_callback_cannot_replace_screen(self):
        def mutate(order,job):
            results=self.export(order,job)
            save(job/'preflight.json',{})
            return results
        with self.assertRaisesRegex(ValueError,'changed preflight'):
            intent.build(self.c,self.job,mutate)
        self.assertFalse((self.job/'case.json').exists())

    def test_legacy_scope_and_downgrade(self):
        c=intent.build(self.c,self.job,self.export)
        old_order=intent._draft(c,legacy=True)
        save(self.root/'old.intent',old_order)
        old_rec=dict(schema='simplecam.export/1',mode='reimport',
                     work_order=intent.reference(self.root/'old.intent'),native={},
                     steps={p['id']:p['sha256']for p in c['parts']},design_sha256=old_order['design_sha256'])
        save(self.root/'old.receipt',dict(old_rec,receipt_sha256=digest(old_rec)))
        link=c['closure']['intent']
        link['receipt']=intent.reference(self.root/'old.receipt')
        with self.assertRaisesRegex(ValueError,'legacy receipt'):intent.verify(c,self.job)
        link.pop('design_sha256')
        # Observations are not in the old design contract. The measurement module validates them separately.
        c['metrology']={'targets':[]}
        info=intent.analyze(c,dict(root=self.job,parts=key_by_id(c['parts'])))
        self.assertEqual(info['preflight_phase'],'legacy_unbound')
        self.assertTrue(info['verified'])
        with self.assertRaisesRegex(ValueError,'legacy receipt'):intent.verify(dict(c,dfam={}),self.job)
        with self.assertRaisesRegex(ValueError,'owner changed'):
            intent.publish(c,self.root/'old.intent',self.root,self.root,mode='reimport')

    def test_relative_owner_sources_and_missing_approval(self):
        save(self.root/'basis.json',dict(ms=10))
        self.c['design']['sources']=[dict(file='basis.json',sha256=sha(self.root/'basis.json'))]
        c=intent.build(self.c,self.job,self.export,root=self.root)
        intent.verify(c,self.job)
        save(self.root/'basis.json',dict(ms=20))
        with self.assertRaisesRegex(ValueError,'changed evidence'):
            intent.verify(c,self.job)
        self.assertIn('source.preflight',[f['code'] for f in self.plan(self.c)['findings']])
        with self.assertRaisesRegex(ValueError,'preflight'):
            intent.build(self.c,self.root/'other',self.refusal,root=self.root)

    def test_relative_metrology_changes_decision_and_needs_rebinding(self):
        c=self.c
        c.pop('assembly')
        c['machine']['tolerances']=dict(printed=.1,offset=.05)
        profile=dict(model='P2S',process='fdm',nozzle_mm=.4,layer_mm=.2,material='PETG',
                     plate='synthetic',preset_sha256=digest('preset'),slice_sha256=digest('file'))
        dims=[dict(id=d,part='g',index=0,kind='bore',axis='Z',direction=d,nominal_mm=6.,review_mm=.5)
              for d in 'XY']
        kit=gauges.seal(dict(schema='simplecam.gauges/1',units='mm',id='sample',profiles={'lab':profile},
                             specimens=list('abc'),measures=dims,tests=[]))
        obs=dict(schema='simplecam.measurements/1',kit_sha256=kit['kit_sha256'],state='complete',
                 origin='simulation',profile='lab',slice_sha256=profile['slice_sha256'],device_id='lab',
                 resolution_mm=.01,instrument_uncertainty_mm=.02,run_id='dry',instrument='mock',lot='L1',
                 conditioning='dry',cooled=True,zeroed=True,as_printed=True,same_process=True,inside_checked=True,
                 samples=[dict(id=n,mm={'X':5.82,'Y':6.},fits={})for n in kit['specimens']])
        record=gauges.record(kit,obs)
        save(self.root/'sample.json',record)
        I=[[1,0,0],[0,1,0],[0,0,1]]
        for p in c['parts']:
            p.pop('geometry');p.pop('aabb_mm')
            p.update(rotation=I,matrix_mm=[row+[0] for row in I]+[[0,0,0,1]])
        c['parts'][0].update(planned_preset_sha256=profile['preset_sha256'],planned_plate='synthetic')
        c['parts'][1].update(bounds_mm=[5.2,5.2,10])
        c['fits']=[dict(id='gap',parts=['base','slide'],kind='rotate',model='pair',
                        min_mm=.45,max_mm=1.5,values_mm=[6.,5.2],features=[
                            dict(part=k,center=[0,0,0],axis='Z',span='X',mm=mm,hole=hole)
                            for k,mm,hole in [('base',6.,True),('slide',5.2,False)]])]
        self.assertFalse([v for v in intent.preflight(c)['findings'] if v['status']=='blocked'])
        c['metrology']=dict(owner='lab',mode='simulation',scope_sha256=record['result']['scope_sha256'],
            records=[dict(file='sample.json',sha256=sha(self.root/'sample.json'))],targets=[
                dict(part='base',kind='bore',fit='gap',nominal_mm=6.,axis='Z',eligible=True,
                     profile='round',preset_sha256=profile['preset_sha256'])])
        before=self.plan(c)
        self.assertEqual(before['findings'],intent.preflight(c,root=self.root)['findings'])
        self.assertIn('fit.margin',[v['code']for v in before['findings']if v['status']=='blocked'])
        with self.assertRaisesRegex(ValueError,'preflight'):
            intent.build(c,self.root/'tight',self.refusal,root=self.root)
        # A different, less demanding task with a positive margin to exercise the successful handoff.
        c.update(project='other')
        c['fits'][0]['min_mm']=.2
        def export(order,job):
            result={}
            for k,shape in [('base',bd.Box(10,10,10)-bd.Cylinder(3,12)),('slide',bd.Cylinder(2.6,10))]:
                f=job/(k+'.step')
                bd.export_step(shape,f)
                src=job/(k+'.json')
                save(src,dict(diameter=6 if k=='base' else 5.2))
                result[k]=dict(step=intent.reference(f),native=intent.reference(src))
            return result
        built=intent.build(c,self.job,export,root=self.root)
        self.assertNotIn('metrology',built)
        self.assertIn('metrology',c)
        screen=read(self.job/'preflight.json')
        self.assertAlmostEqual(screen['gauging']['targets'][0]['additional_mm'],.1)
        result=intent.analyze(built,dict(root=self.job,parts=key_by_id(built['parts'])))
        self.assertTrue(result['verified'])
        self.assertIn('calibration.rebind',[f['code']for f in result['findings']])
        save(self.root/'sample.json',{})
        with self.assertRaisesRegex(ValueError,'changed evidence'):
            intent.verify(built,self.job)

    def test_dfam_gate_called_exactly_once(self):
        calls=[]
        def assess(case,ctx):
            calls.append((ctx['root'],ctx['stage']))
            return [item('make','@dfam','blocked','test.invalid','veto','replan')]
        module=types.ModuleType('simplecam.dfam')
        module.assess=assess
        self.c['dfam']={'fixture':True}
        with patch.dict(sys.modules,{'simplecam.dfam':module}):
            self.compare(self.c,'test.invalid')
            self.assertEqual(calls,[(self.root.resolve(),'plan')]*3)
            c=deepcopy(self.c)
            c.pop('design')
            save(self.root/'case.json',c)
            report=review.evaluate(self.root/'case.json',self.root/'check')
            self.assertEqual(len(calls),4)
            self.assertEqual(calls[-1],(self.root.resolve(),'check'))
            self.assertEqual(sum(x['code']=='test.invalid' for x in report['findings']),1)


if __name__=='__main__':
    unittest.main()
