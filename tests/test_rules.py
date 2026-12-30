"""The catalog is a set of bounded checks, never an implicit release."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.common import digest,sha,save
from simplecam import rulebase as rb,rules,feedback,intent,capability

class TestRules(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory();self.addCleanup(d.cleanup);self.home=Path(d.name)
        self.machine=dict(model='P2S',nozzle_mm=.4,layer_mm=.2)
        self.rule=dict(id='skin',metric='floor_mm',unit='mm',source='owner',version='3',action='rebuild',
                       scope=dict(process='fdm',material='PETG'),limit=.6,severity='blocked')
        self.p=dict(id='A',material='PETG',stock=False,bounds_mm=[40,40,1])
        self.feature=dict(id='floor',metric='floor_mm',unit='mm',whole_part=True,value=.3,
                         parameter=dict(name='Base',limits_mm=[.25,.8]))
        self.p['manufacturing']=[self.feature]
        self.c=dict(project='unit',revision='1',intent='keep',machine=self.machine,parts=[self.p],
                    rulebook=dict(requirements=[self.rule]))
        self.ctx=dict(profile=capability.profile(self.machine)[0],root=self.home,parts={'A':self.p})
        self.controls=[dict(id=tag,value=v,expected=tag,source='fixture',unit='mm',context=self.rule['scope'])
                       for tag,v in (('pass',.6),('fail',.59))]

    def screen(self,stage='check'):
        self.findings=[]
        return rules.evaluate(self.c,self.ctx,stage,self.findings)

    def measured(self,v=.6):
        self.ctx['oriented_dfm']=dict(A=dict(engine='unit',sha256='a'*64,
            data=dict(rules=dict(version='1',outcomes=[dict(rule='printing.clearance',evaluated=0,status='passed'),
                dict(rule='printing.gap',evaluated=1,unmeasured=1,status='failed'),
                dict(rule='printing.depth',status='not_evaluated')]),
                wall_thickness=dict(items=[dict(lying=True,thickness_mm=v,location=[3,2,1])]))))

    def test_rule_units_and_qualifiers(self):
        for wrong in [dict(unit='inch'),dict(limit=True),dict(limit=float('inf')),dict(scope={'process':'cnc'}),
                      dict(scope={'process':'fdm','role':' '}),dict(action=''),dict(scope=dict(process='fdm',support='no'))]:
            with self.assertRaises(ValueError):rb.check(dict(self.rule,**wrong))
        self.assertIsNone(rb.applies(self.rule,{'process':'fdm'}))
        self.assertIs(rb.applies(self.rule,{'material':'PLA'}),False)

    def test_proposal_intersection_and_detached_copy(self):
        self.c['rulebook']['requirements'].append(dict(self.rule,id='warn',limit=.88,severity='warning'))
        self.assertEqual(intent.preflight(self.c)['edits']['manufacturing'][0]['proposed'],.6)
        self.assertEqual(intent.propose_dimensions(self.c)['parts'][0]['manufacturing'][0]['value'],.6)
        self.assertEqual(self.feature['value'],.3)
        self.p['material']='PLA'
        self.assertEqual(self.screen()['proposals'][0]['proposed'],.4)
        self.feature['parameter']['limits_mm'][1]=.38
        self.assertFalse(self.screen()['proposals'])
        self.assertIn('rule.no_interval',[x['code'] for x in self.findings])

    def test_no_feature_zero_unknown_and_section(self):
        self.measured()
        self.c['rulebook'].update(required=[dict(id='fit',part='A',check='printing.clearance')],
                                  sections={'A':[{'id':'flange'}]})
        b=self.screen()
        self.assertEqual([o['coverage'] for o in b['external']['A']['outcomes']],['no_features','incomplete','disabled'])
        self.assertTrue({'rule.required','rule.section'}<={f['code'] for f in self.findings if f['status']=='unknown'})

    def test_material_scope(self):
        self.p.pop('material')
        self.assertEqual(self.screen()['decisions'][-1]['status'],'unknown')
        self.p.update(material='unlisted',bed_c=999)
        self.assertTrue({'device.material','device.bed'}<={f['code'] for f in capability.constraints(self.c,self.ctx['profile'])})

    def test_prior_declaration_cannot_close(self):
        self.feature['value']=.6
        self.assertEqual(self.screen('plan')['decisions'][-1]['status'],'pass')
        self.assertEqual(self.screen()['decisions'][-1]['status'],'unknown')
        self.measured()
        self.assertEqual(self.screen()['decisions'][-1]['status'],'pass')
        self.measured(.24)
        self.assertEqual(self.screen()['decisions'][-1]['status'],'blocked')

    def test_limits_and_screen_cannot_be_softened(self):
        self.rule.update(limit=.2)
        self.assertEqual(self.screen()['proposals'][0]['proposed'],.4)
        self.feature.pop('parameter')
        self.assertFalse(self.screen()['proposals'])
        self.p.update(stock=True)
        self.assertFalse(self.screen()['facts'])

    def test_thermal_header_and_declared(self):
        self.c['closure']=dict(slicing=dict(plates=[dict(id='plate',parts=[{'id':'A'}],preset=dict(bed_c=999))]))
        self.ctx['results']=dict(slicing=dict(plates=[dict(id='plate',paths=[dict(observed=dict(
            bed_temperature='999',nozzle_temperature='bad'))])]))
        self.screen()
        self.assertCountEqual([f['status']for f in self.findings if f['code']=='device.thermal'],['blocked','blocked','unknown'])

    def test_bound_coupon_is_not_geometry(self):
        self.ctx['process_tests']=dict(bindings=[dict(id='sample',part='A',feature='mouth',family='foot',screening_bore_mm=3.9)])
        self.rule.update(metric='bore_mm',limit=4)
        self.assertEqual(self.screen()['decisions'][-1]['status'],'blocked')
        self.rule.update(limit=3.5)
        self.assertEqual(self.screen()['decisions'][-1]['status'],'unknown')

    def test_controlled_recheck(self):
        a=dict(id='skin',unit='mm',feature='left',op='min',criteria='1',limit=.6)
        old=dict(code='rule.requirement',issue_id='skin',proof=a,status='blocked')
        proof=dict(a,coverage='measured',method='STEP')
        def passed(**edits):
            return feedback.proven(old,[dict(old,status='pass',proof=dict(proof,**edits))])
        self.assertTrue(passed())
        for bad in [dict(limit=.5),dict(method='declaration'),dict(feature='right'),dict(criteria='2'),dict(coverage='incomplete')]:
            self.assertFalse(passed(**bad))
        self.assertFalse(feedback.proven(old,[]))

    def trial(self,with_step=True):
        if with_step:self.measured(.55)
        report=dict(schema='simplecam.report/1',stage='check',project='fixture',case_sha256=digest(self.c),rules=self.screen())
        report['report_sha256']=digest(report);save(self.home/'report.json',report)
        prior=rb.advance('candidate',self.rule,'editor','example')
        self.assertRaises(ValueError,rb.advance,'active',prior,'owner','jump')
        return rb.advance('trial',prior,'test','fixture',fixtures=self.controls,reports=[self.home/'report.json'])

    def test_only_measured_history_and_positive_negative_controls(self):
        doc=self.trial(False);proof=doc['log'][1]['validation']
        self.assertEqual(proof['measured'],0)
        with self.assertRaises(ValueError):rb.advance('active',doc,'owner','approve',reviewed=digest(proof))
        with self.assertRaises(ValueError):rb.controls(self.rule,self.controls[:1])
        self.controls[0]['value']=.1
        self.assertFalse(rb.controls(self.rule,self.controls)['ok'])

    def test_accept_changes_then_retire(self):
        doc=self.trial();proof=doc['log'][1]['validation']
        self.assertEqual((proof['measured'],len(proof['changed'])),(1,1))
        for kw in (dict(reviewed=digest(proof)),dict(reviewed='unreviewed',accept_changes=True)):
            with self.assertRaises(ValueError):rb.advance('active',doc,'owner','approve',**kw)
        active=rb.advance('active',doc,'owner','approve',reviewed=digest(proof),accept_changes=True)
        self.c['rulebook']=dict(records=[])
        for record,hits in ((active,1),(rb.advance('retired',active,'owner','retire'),0)):
            p=self.home/'head.json';save(p,record)
            self.c['rulebook']['records']=[dict(file=p.name,sha256=sha(p))]
            self.assertEqual(len(rb.select(self.c,self.home)['rules']),hits)
        active['rule']['limit']=.01
        with self.assertRaises(ValueError):rb.verify(active)
        save(p,active)
        with self.assertRaises(ValueError):rb.select(self.c,self.home)

    def test_mixed_authority(self):
        import json
        case=json.loads((Path(__file__).resolve().parents[1]/'examples/fixture/concept.json').read_text(encoding='utf8'))
        case['parts'][0]['sha256']='0'*64
        case['parts'][1]['manufacturing']=[dict(id='same',metric='bore_mm',unit='mm',value=4.8,
                                                  parameter=dict(name='bore',limits_mm=[4.6,4.9]))]
        self.assertEqual(intent.preflight(case)['edits']['assignments'],[])
        with self.assertRaises(ValueError):intent.propose_dimensions(case)
        self.p['manufacturing'].append(dict(self.feature,id='shared',metric='wall_mm',value=.8))
        self.assertEqual(self.screen()['proposals'],[])
        self.p['manufacturing']=[dict(self.feature,id='angle',metric='slope_deg',unit='deg')]
        with self.assertRaises(ValueError):self.screen()

    def test_partial_gap(self):
        self.rule.update(metric='slot_mm',limit=.6)
        self.measured()
        data=self.ctx['oriented_dfm']['A']['data']
        data.update(partial=True,gaps=dict(items=[dict(gap_mm=.8),dict(gap_mm=None)]))
        self.assertEqual(self.screen()['decisions'][-1]['status'],'unknown')
        data['gaps']['items'][0]['gap_mm']=.5
        self.assertEqual(self.screen()['decisions'][-1]['status'],'blocked')

    def test_join_and_fit_obligations_survive_omission(self):
        old=dict(code='fit.nominal',status='blocked',target='joint',parts=['A'],question='fit',
                 budget_mm=dict(min_allowed_mm=.1,max_allowed_mm=.5))
        snap=dict(old,code='join.snap',issue_id='key',question='retain')
        parts={'A':dict(self.p,sha256='old'),'B':dict(self.p,id='B',sha256='old')}
        current={'A':dict(self.p,sha256='new',dfm=True)}
        prev=dict(project='unit',schema='simplecam.report/1',intent='keep',profile_sha256=digest(self.ctx['profile']),
                  parts=parts,findings=[old,snap])
        findings=[dict(old,status='unknown',code='fit.limits')]
        for i in range(2):
            save(self.home/'old',dict(prev,report_sha256=digest(prev)))
            change=feedback.compare(self.home/'old',self.c,current,self.ctx['profile'],findings)
            self.assertEqual(change['removed'],['B']if not i else [])
            self.assertEqual([x['disposition'] for x in change['history']],['review','review'])
            prev.update(changes=change,findings=findings,parts=current)
            findings=[]

    def test_handling(self):
        from simplecam.joining import handling
        ops=[dict(id=str(i),link='one',tool=name,fixture_pose=pose)for i,(name,pose)in
             enumerate([('hand','up'),('hex',None),('hex','down')])]
        findings=[]
        a=handling(dict(steps=ops,max_tool_changes=0),{'one':{}},findings)
        self.assertEqual(a['turns'],dict(status='unknown',limit=None,minimum=1,complete=False))
        self.assertEqual(a['tool_changes']['status'],'warning')

    def test_assembly_scope_and_duty(self):
        self.rule.update(metric='in_place_mm')
        self.feature.update(metric='in_place_mm')
        with self.assertRaises(ValueError):self.screen()
        self.rule['scope'].update(assembly_mode='in_place',duty='bearing')
        self.p['assembly_mode']='separate'
        with self.assertRaises(ValueError):self.screen()
        self.p['assembly_mode']='in_place'
        self.assertFalse(self.screen()['proposals'])
        self.p['duty']='bearing'
        self.assertEqual(self.screen()['proposals'][0]['proposed'],.6)
        self.c['rulebook']['required']=[dict(id='load',part='A',check='cae.stiffness',condition='bearing-1')]
        row=dict(code='cae.stiffness',parts=['A'],status='pass',target='other')
        proof=[row]
        rules.evaluate(self.c,self.ctx,'check',proof)
        self.assertIn('rule.required',[r['code']for r in proof])
        proof=[dict(row,target='bearing-1')]
        rules.evaluate(self.c,self.ctx,'check',proof)
        self.assertNotIn('rule.required',[r['code']for r in proof])

    def test_recipe_pins(self):
        a=intent.draft(self.c)['design_sha256']
        self.rule.update(limit=.65)
        self.assertNotEqual(a,intent.draft(self.c)['design_sha256'])
        before=self.screen()['active_sha256']
        self.c.update(closure=dict(localcheck=dict(parts=['A'],min_bore_mm=3)))
        self.assertNotEqual(before,self.screen()['active_sha256'])
