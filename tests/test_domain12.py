"""No modeler, solver, machine, or product-specific names required."""
from copy import deepcopy
from pathlib import Path
import sys, unittest
S=Path(__file__).resolve().parents[1]/'skills/simplecam'
sys.path.insert(0,str(S/'scripts'))
from simplecam import dfam,synthesis
from simplecam.common import read


class Domains(unittest.TestCase):
    def setUp(self):
        self.s=read(S/'assets/concept.json')
        self.s['machine']['tolerances']=dict(stock=.05,printed=.1,offset=.05)
        self.s['interfaces'][0].update(methods=['connector'],access_mm=9)
        self.rule=dict(inner_range_mm=[4.2,4.9],outer_mm=4,min_mm=.05,max_mm=.95)
        self.connector=dict(fit=self.rule,stop=dict(overlap_mm=.8,release_mm=1.5),fit_ids=['left'])
        self.s['synthesis']=dict(interfaces={'joint':{'connector':self.connector}})
        self.v=dict(function='foot',name='shared',limits_mm=[4.2,4.5],fit_ids=['left'])
        self.s['variables']=[self.v]
        self.ids={'foot':'A','guide':'B'}

    def second(self):
        self.s['interfaces'].append(dict(self.s['interfaces'][0],id='back'))
        self.s['synthesis']['interfaces']['back']={'connector':dict(fit=dict(self.rule,min_mm=.15),fit_ids=['right'])}
        self.v['fit_ids'].append('right')

    def bank(self):
        return dfam.explore(self.s)

    def test_multisite_intersection_propagated_and_guide_recomputed(self):
        self.second();original=deepcopy(self.s)
        doc=dfam.decide(self.s,self.ids)
        self.assertEqual(original,self.s)
        out=dfam.handoff(doc)['SolidCraft']
        self.assertEqual(out['variables'][0]['feasible_mm'],[4.45,4.5])
        for d in out['synthesis']['interfaces'].values():
            self.assertEqual(d['fit']['feasible_mm'],[4.45,4.5])
            self.assertAlmostEqual(d['fit']['inner_mm'],4.475)
            self.assertAlmostEqual(d['fit']['budget']['nominal'],.475)
        self.assertAlmostEqual(out['synthesis']['interfaces']['joint']['guide']['receiver']['width_mm'],4.475)
        self.assertFalse(doc['physical_release'])

    def test_multisite_conflict_core(self):
        self.second()
        self.rule['max_mm']=.62
        bank=self.bank()
        self.assertEqual(bank['status'],'no_candidate')
        issue=bank['rejections'][0]['conflicts'][0]
        self.assertEqual(issue['reason'],'empty_domain')
        self.assertEqual([c['joint'] for c in issue['core']],['back','joint'])
        self.assertAlmostEqual(issue['gap_mm'],.03)

    def test_missing_mapping_does_not_issue_a_dimension(self):
        del self.v['fit_ids']
        self.v['limits_mm']=[4.2,4.21]
        out=dfam.handoff(dfam.decide(self.s,self.ids))['SolidCraft']
        self.assertEqual(out['variables'][0]['status'],'binding_required')
        self.assertNotIn('fit',out['synthesis']['interfaces']['joint'])
        self.assertNotIn('guide',out['synthesis']['interfaces']['joint'])

    def test_legacy_signature(self):
        del self.v['fit_ids']
        doc=dfam.decide(self.s,self.ids,_legacy=True)
        self.assertEqual(dfam.verified(doc),doc['selection'])
        self.assertNotIn('domain',doc['selection'])
        self.v.update(fit_ids=['left'])
        with self.assertRaises(ValueError):dfam.decide(self.s,self.ids,_legacy=True)

    def test_unauthorized_or_incomplete_sites(self):
        for change in [dict(fit_ids=['missing']),dict(fit_ids=['left','left']),dict(function='guide'),
                       dict(uses=[dict(fit='right',feature='feature',surface='face',datum='axis')])]:
            with self.assertRaises(ValueError):dfam.explore(dict(self.s,variables=[dict(self.v,**change)]))
        self.connector.update(quantity=2,fit_ids=['left','omitted'])
        self.assertEqual(self.bank()['status'],'no_candidate')

    def test_missing_tolerance_never_creates_midpoint(self):
        del self.s['machine']['tolerances']['printed']
        rec=self.bank()['options'][0]['domain']['variables'][0]
        self.assertEqual(rec['status'],'missing_tolerance')
        self.assertNotIn('value_mm',rec)

    def test_shared_drive_limits_and_increment(self):
        self.second()
        stock=self.s['functions'][1];stock.pop('features')
        stock.update(stock_sha256='1'*64)
        self.connector.pop('stop')
        self.s['synthesis']['interfaces']['back']['connector']['fit']=dict(
                 inner_mm=5.54,outer_mm=5,min_mm=.05,max_mm=.70)
        self.rule.update(max_mm=.70)
        self.v.update(limits_mm=[4.31,4.55],fit_ids=['left'])
        drive=dict(id='drive',diameter_fit='right',flat_fit='left',max_backlash_deg=22,increment_mm=.02)
        self.s['domain']=dict(transmissions=[drive])
        row=self.bank()['options'][0]
        domain=row['domain']['variables'][0]
        self.assertAlmostEqual(domain['value_mm'],4.32)
        self.assertLess(domain['feasible_mm'][1],4.55)
        self.assertAlmostEqual(row['synthesis']['interfaces']['joint']['fit']['inner_mm'],4.32)
        self.assertEqual(dfam.handoff(dfam.decide(self.s,self.ids))['SolidCraft']['transmissions'],[drive])
        self.v['limits_mm']=[4.50,4.55]
        self.assertIn('empty_domain',self.bank()['reasons'])
        self.v['limits_mm']=[4.31,4.55]
        drive['increment_mm']=.5
        self.assertIn('drive_step_empty',self.bank()['reasons'])
        drive.update(max_backlash_deg=15,increment_mm=.02)
        self.assertIn('drive_window_empty',self.bank()['reasons'])

    def test_work_order_checks_complete_use_set_and_owner(self):
        self.second();doc=dfam.decide(self.s,self.ids)
        row=doc['selection']
        pair=dict(part='A',name='shared',index=0,limits_mm=self.v['limits_mm'])
        case=dict(dfam=doc,fits=[dict(id=k,parts=['A','B'],model='pair',values_mm=[4.46,4],
                 min_mm=m,max_mm=.95,parameter=pair) for k,m in [('left',.05),('right',.15)]])
        self.assertEqual(synthesis.validate_order(case,row),[])
        for change in [dict(values_mm=[4.47,4]),dict(parameter=dict(pair,index=1)),
                       dict(parameter=dict(pair,limits_mm=[4,6])),dict(parameter=dict(pair,name='other'))]:
            c=deepcopy(case);c['fits'][1].update(change)
            self.assertEqual(synthesis.validate_order(c,row)[0]['code'],'dfam.variable_binding')
        case['fits'].append(dict(case['fits'][0],id='undeclared'))
        self.assertEqual(synthesis.validate_order(case,row)[0]['code'],'dfam.variable_binding')


class Loads(unittest.TestCase):
    def setUp(self):
        self.s=read(S/'assets/concept.json')
        self.s['interfaces'][0].update(methods=['connector','screw'],access_mm=9)
        self.s['functions'][1].pop('features')
        self.s['functions'][1]['up']=['+X','+Z']
        self.q=dict(id='push',target='guide',surface='pad',path=['joint'],failure_mode='bending',
                    N=1,direction='+X',limit_mm=.5,source='owner requirement')
        self.s['loads']=[self.q]
        self.section=dict(load='push',surface='pad',width_mm=10,depth_mm=6,span_mm=24,wall_mm=2,
                          E_MPa=2000,source='test assumption')
        self.s['domain']=dict(sections=[self.section])

    def bank(self):
        return dfam.explore(self.s)

    def test_structural_tradeoff_and_perturbation(self):
        # Same space, same force, no claim of a resolved CAE case.
        low=self.bank();best=low['options'][0]
        self.assertEqual({r['domain']['sections'][0]['style'] for r in low['options']},{'web','ribbed','box'})
        self.assertEqual(best['domain']['sections'][0]['style'],'web')
        self.assertEqual(best['domain']['loads'][0]['up'],'+Z')
        self.assertEqual(best['domain']['loads'][0]['required_stiffness_N_mm'],2)
        self.q['N']=10
        high=self.bank()['options'][0]
        self.assertEqual(high['domain']['sections'][0]['style'],'ribbed')
        self.assertEqual(high['domain']['loads'][0]['status'],'review_required')
        self.assertNotEqual(high['id'],best['id'])
        self.q.update(direction='+Z')
        self.assertEqual(self.bank()['options'][0]['domain']['loads'][0]['up'],'+X')
        handoff=dfam.handoff(dfam.decide(self.s,dict(guide='B',foot='A')))
        self.assertEqual(handoff['Genovate']['critical_surfaces'][0]['surface'],'pad')
        self.assertEqual(handoff['SimpleCAE']['tasks'][0]['force_world_N'],[0,0,10])
        self.assertFalse(handoff['physical_release'])

    def test_hard_limits_filter_only_declared_constraints(self):
        self.q.update(max_abs_z=.25,method_limits={'joint':{'connector':dict(max_N=.75,source='test limit')}})
        bank=self.bank()
        self.assertEqual({r['methods']['joint'] for r in bank['options']},{'screw'})
        self.assertEqual({r['domain']['loads'][0]['up'] for r in bank['options']},{'+Z'})
        self.assertTrue({'method_limit','load_axis'}<=bank['reasons'].keys())
        self.assertIn('joint/method_limit/push',bank['options'][0]['pending'])
        self.q['method_limits']['joint']['screw']=dict(max_N=.95,source='test')
        self.assertEqual(self.bank()['status'],'no_candidate')

    def test_partial_budget_reports_incomplete(self):
        self.s['budget']=1;self.q['direction']='+Z';self.q['max_abs_z']=.2
        self.assertEqual(self.bank()['status'],'search_incomplete')

    def test_scope_and_limit_source_validation(self):
        for change in [dict(max_abs_z=1.1),dict(max_abs_z=.5,source=''),dict(path=['wrong']),
                       dict(path=['joint','joint']),dict(path=[]),dict(surface='unrelated')]:
            with self.assertRaises(ValueError):dfam.explore(dict(self.s,loads=[dict(self.q,**change)]))
        self.section['span_mm']=80
        self.assertEqual(self.bank()['status'],'no_candidate')

    def test_no_implicit_authority_or_cae_success(self):
        del self.q['path'],self.q['surface'],self.q['failure_mode'],self.q['limit_mm'],self.s['domain']
        r=self.bank()['options'][0]
        task=r['domain']['loads'][0]
        self.assertFalse(task['path_declared'])
        self.assertIsNone(task['required_stiffness_N_mm'])
        self.assertIn('guide/path/push',r['pending'])
        self.assertFalse(r['domain']['physical_release'])
