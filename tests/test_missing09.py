"""Before CAD, a missing process bound requires evidence, not an invented number."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import intent,review
from simplecam.common import digest,read,save

class TestMissingLimits(unittest.TestCase):
    def setUp(self):
        self.span=dict(id='roof',metric='bridge_mm',value=35,unit='mm',
                       parameter=dict(name='span',limits_mm=[5,40]))
        self.p=dict(id='beam',stock=False,bounds_mm=[60,15,18],material='PETG',manufacturing=[self.span])
        self.c=dict(schema='simplecam.case/1',project='unit',revision='1',intent='support',
                    parts=[self.p],machine=dict(model='P2S',nozzle_mm=.4,layer_mm=.2))
        self.bound=dict(id='fixture',scope=dict(process='fdm',material='PETG',feature='roof'),
                        version='1',severity='blocked',source='synthetic',action='redesign',
                        metric='bridge_mm',limit=12,unit='mm')

    def screen(self):
        before=deepcopy(self.c)
        r=intent.preflight(self.c)
        self.assertEqual(self.c,before)
        self.assertFalse(r['physical_release'])
        self.rows=r['findings']
        self.requests=r['process_tests']['requests']
        self.facts=r['rules']['facts']
        self.edits=r['edits']['manufacturing']
        return r

    def code(self,code):
        return [r for r in self.rows if r['code']==code]

    def test_bridge_waits_for_scope_and_acceptance(self):
        screen=self.screen()
        row,=self.code('rule.missing_limit')
        self.assertEqual((row['status'],row['issue_id'],row['owner']),('unknown','bridge_mm@roof','process'))
        self.assertFalse(self.edits)
        task,=self.requests
        self.assertEqual(task['request']['levels'],[35])
        self.assertEqual(task['request']['acceptance'],{'max_sag_mm':None})
        self.assertTrue({'axis_deg','acceptance','device_id','lot'}<=set(task['missing']))
        with TemporaryDirectory() as td:
            d=Path(td)
            save(d/'case.json',self.c)
            r=review.evaluate(d/'case.json',d/'plan','plan')
            self.assertIn('roof',next(t['action'] for t in r['feedback'] if t['code']=='rule.missing_limit'))
            self.assertEqual(read(d/'plan/process_tests.json'),screen['process_tests'])

    def test_only_matching_limit_controls_edit(self):
        self.c['rulebook']=dict(requirements=[self.bound])
        self.bound['scope'].update(direction='X',plate='PEI',preset_sha256=digest('setup'))
        self.p.update(planned_plate='PEI',planned_preset_sha256=digest('setup'))
        self.screen()
        self.assertFalse(self.edits)
        self.assertEqual(len(self.requests),1)
        self.span['direction']='X'
        self.screen()
        self.assertFalse(self.code('rule.missing_limit') or self.requests)
        self.assertEqual(self.code('rule.requirement')[0]['status'],'blocked')
        self.assertEqual(self.edits[0]['proposed'],12)
        self.assertEqual(intent.propose_dimensions(self.c)['parts'][0]['manufacturing'][0]['value'],12)
        for key,value in [('material','ABS'),('feature','other'),('direction','Y'),('plate','other')]:
            original=self.bound['scope'][key]
            self.bound['scope'][key]=value
            self.screen()
            self.assertEqual(len(self.code('rule.missing_limit')),1)
            self.assertFalse(self.edits)
            self.bound['scope'][key]=original

    def test_geometric_limit_does_not_become_a_device_bound(self):
        self.c['closure']=dict(localcheck=dict(parts=['beam'],bridge_max_mm=17))
        self.screen()
        self.assertEqual(self.code('rule.bridge_mm')[0]['status'],'warning')
        self.assertFalse(self.requests or self.edits)
        self.c['closure']['localcheck']['parts']=[]
        self.screen()
        self.assertEqual(len(self.requests),1)

    def test_legacy_and_named_wall_agree(self):
        feature=dict(id='skin',metric='wall_mm',unit='mm',value=.5,whole_part=True)
        for legacy,named in [(True,False),(False,True),(True,True)]:
            self.p['manufacturing']=[feature] if named else []
            if legacy:self.p['wall_mm']=.5
            else:self.p.pop('wall_mm',None)
            self.screen()
            row,=self.code('design.wall_mm')
            self.assertEqual(row['status'],'blocked')
            self.assertEqual(len(self.facts),1)
            request,=self.requests
            self.assertEqual((request['family'],request['request']['levels']),('wall',[.5]))
            self.assertEqual(len(request['sources']),1)

    def test_whole_and_local_identity(self):
        self.p['floor_mm']=.6
        f=dict(id='skin',metric='floor_mm',unit='mm',value=.7,whole_part=True,
               parameter=dict(name='thickness',limits_mm=[.1,1]))
        self.p['manufacturing']=[f]
        self.screen()
        self.assertEqual(self.code('rule.declaration_conflict')[0]['status'],'blocked')
        self.assertFalse(self.edits)
        f.update(whole_part=False)
        self.screen()
        self.assertFalse(self.code('rule.declaration_conflict'))
        self.assertEqual(len(self.facts),2)
        f.update(value=.2)
        self.screen()
        self.assertTrue(self.code('rule.declaration_conflict'))
        self.assertFalse(self.edits)

    def test_unrelated_local_field_cannot_silently_edit_part_minimum(self):
        self.p['wall_mm']=.5
        self.p['manufacturing']=[dict(id='outer',metric='wall_mm',unit='mm',value=.65,
                                      parameter=dict(name='wall',limits_mm=[.1,1.5]))]
        self.screen()
        self.assertFalse(self.edits)
        self.assertTrue(self.code('rule.owner_alias'))
        self.p['manufacturing'][0].update(value=.5,whole_part=True)
        self.screen()
        self.assertEqual(self.edits[0]['proposed'],.8)
        self.assertEqual(intent.propose_dimensions(self.c)['parts'][0]['wall_mm'],.8)

    def test_duplicate_feature_rows(self):
        self.p['manufacturing'].append(deepcopy(self.span))
        self.screen()
        self.assertEqual((len(self.requests),len(self.facts),len(self.code('rule.missing_limit'))),(1,1,1))
        self.p['manufacturing'][1].update(value=10)
        self.screen()
        self.assertEqual(self.code('rule.declaration_conflict')[0]['status'],'blocked')
        self.assertFalse(self.requests or self.edits)
        self.p['manufacturing'].append(dict(id='slot',metric='horizontal_bore_mm',unit='mm',value=5))
        self.screen()
        self.assertEqual([q['family'] for q in self.requests],['horizontal_bore'])

    def test_group_only_equivalent_scopes(self):
        self.span.update(axis_deg=90,parameters={'anchor_a_mm':1.25})
        self.p['manufacturing'].extend([dict(self.span,id='other',value=24),dict(self.span,id='side',axis_deg=0)])
        self.p.update(support=True,planned_preset_sha256='b'*64)
        self.screen()
        self.assertEqual(len(self.requests),2)
        for r in self.requests:
            self.assertEqual(r['reason'],'unsupported_alternative')
            q=r['request']
            self.assertIsNone(q['scope']['preset_sha256'])
            self.assertEqual(q['levels'],[24,35] if q['axis_deg']==90 else [35])
            self.assertEqual(q['parameters']['anchor_a_mm'],1.25)

    def test_different_directions_and_process_identifiers_do_not_merge(self):
        self.span.update(direction='cross')
        self.p['manufacturing'].append(dict(self.span,id='long',direction='long'))
        self.c['parts'].append(dict(self.p,id='second',process_scope_sha256=digest('process')))
        self.screen()
        self.assertEqual(len(self.requests),4)
        self.assertTrue(all(q['request']['axis_deg'] is None for q in self.requests))

    def test_bound_request_has_priority_over_generic_coupon(self):
        self.span.update(axis_deg=90)
        self.c['machine']['device_id']='test'
        scope=dict(self.c['machine'],process='fdm',material='PETG',lot='test',plate='PEI',
                   support=False,conditioning='dry',environment='room',preset_sha256=digest('synthetic'),
                   nozzle_c=220,bed_c=60,flow_ratio=1,speed_mm_s=30,fan_pct=50)
        self.p.update(planned_plate='PEI',planned_preset_sha256=scope['preset_sha256'],support=False,
                      conditioning='dry',lot='test',process_scope_sha256=digest(scope))
        req=dict(family='bridge',axis_deg=90,levels=[35],acceptance=dict(max_sag_mm=.2),scope=scope)
        target=dict(id='q',owner='test',part='beam',part_sha256=digest(self.p),feature='roof',request=req)
        self.c['process_tests']=dict(targets=[target])
        self.screen()
        t,=self.requests
        self.assertEqual(t['reason'],'missing_observations')
        req.update(axis_deg=180)
        self.screen()
        self.assertEqual(len(self.requests),2)
        req.update(axis_deg=90,parameters={'anchor_a_mm':2})
        self.screen()
        self.assertEqual(len(self.requests),2)
        req.update(parameters={})
        self.span['value']=35.0000001
        target['part_sha256']=digest(self.p)
        self.screen()
        self.assertEqual(len(self.requests),2)

    def test_only_declared_process_gaps_and_explicit_critical_features(self):
        self.p['manufacturing']=[
            dict(id='s',metric='slope_deg',unit='deg',value=30),
            dict(id='b',metric='horizontal_bore_mm',unit='mm',value=3.45),
            dict(id='logo',metric='text_depth_mm',unit='mm',value=.3),
            dict(id='rail',metric='slot_mm',unit='mm',value=1,critical=True)]
        self.screen()
        self.assertEqual({r['proof']['feature'] for r in self.code('rule.missing_limit')},{'rail','s','b'})
        self.assertEqual({r['family'] for r in self.requests},{'overhang','horizontal_bore'})

    def test_unknown_value_and_invalid_coupon(self):
        self.span['value']=None
        self.screen()
        self.assertTrue(self.code('rule.missing_value'))
        self.assertFalse(self.requests or self.edits)
        self.span['value']=20
        for key,bad in [('axis_deg',360),('axis_deg',True),('parameters',dict(depth_mm=5)),('critical','yes')]:
            self.span[key]=bad
            with self.assertRaises(ValueError):self.screen()
            del self.span[key]

if __name__=='__main__':
    unittest.main()
