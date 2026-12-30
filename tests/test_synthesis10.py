"""Pre-CAD design controls with no CAD or solver dependencies."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
S=Path(__file__).resolve().parents[1]/'skills/simplecam'
sys.path.insert(0,str(S/'scripts'))
from simplecam import dfam, synthesis, fits
from simplecam.common import read


class Synthesis(unittest.TestCase):
    def setUp(self):
        self.s=read(S/'assets/concept.json')
        self.s['machine']['tolerances']=dict(stock=.05,printed=.1,offset=.05)
        self.j=self.s['interfaces'][0]
        self.j.update(methods=['connector'],access_mm=9)
        self.fit=dict(inner_range_mm=[4.2,4.9],outer_mm=4,min_mm=.05,max_mm=.95)
        self.stop=dict(overlap_mm=.8,release_mm=1.5)
        self.options=dict(connector=dict(fit=self.fit,stop=self.stop,quantity=2))
        self.s.update(synthesis={'interfaces':{'joint':self.options}})

    def bank(self):
        return dfam.explore(self.s)

    def first(self):
        return self.bank()['options'][0]

    def conflicts(self):
        return {r['reason']for r in self.bank()['eliminated']}

    def test_preserves_legacy_choice(self):
        r=dfam.explore(read(S/'assets/concept.json'))
        self.assertEqual(r['recommended'],'7bedcf80467b85bc9786')
        self.assertNotIn('synthesis',r['options'][0])
        self.assertNotIn('operations',r['options'][0]['cost'])

    def test_receive_dimension_and_withdrawal(self):
        start=deepcopy(self.s)
        row=self.first()
        self.assertEqual(self.s,start)
        r=row['synthesis']['interfaces']['joint']
        self.assertEqual(r['fit']['feasible_mm'],[4.35,4.75])
        self.assertEqual(r['guide']['receiver']['width_mm'],4.55)
        self.assertEqual(r['guide']['insert']['width_mm'],4)
        self.assertEqual(r['guide']['minimum_overlap_mm'],.55)
        self.assertEqual(r['guide']['minimum_release_mm'],1.05)
        self.assertEqual(r['withdraw_mm'],r['insert_mm'][::-1])
        self.assertIn('joint/pattern_pitch',row['pending'])
        self.assertEqual(row['cost']['operations'],4)
        self.assertFalse(row['synthesis']['physical_release'])
        doc=dfam.decide(self.s,dict(foot='A',guide='B'))
        self.assertEqual(dfam.verified(doc),row)
        doc['selection']['synthesis']['interfaces']['joint']['quantity']=50
        with self.assertRaises(ValueError):dfam.verified(doc)

    def test_margin_removes_only_infeasible_method(self):
        self.options['screw']=dict(quantity=4,tools=['driver','wrench'],hold=True,flip=True)
        self.j['methods'].append('screw')
        self.fit['max_mm']=.3
        self.assertEqual(self.first()['methods']['joint'],'screw')
        self.assertIn('fit_window',self.conflicts())
        self.assertEqual(self.first()['cost']['tools'],2)
        self.assertEqual(self.first()['cost']['holds'],4)
        self.assertEqual(self.first()['cost']['flips'],1)
        self.assertEqual(self.first()['cost']['service_operations'],5)

    def test_device_and_stock(self):
        self.fit.pop('inner_range_mm')
        self.fit.update(inner_mm=4.35)
        self.assertTrue(self.first())
        self.s['machine']['tolerances']['printed']=.15
        self.assertEqual(self.bank()['status'],'no_candidate')
        del self.s['machine']['tolerances']['printed']
        self.assertIn('joint/tolerances',self.first()['pending'])
        self.assertNotIn('fit',self.first()['synthesis']['interfaces']['joint'])
        foot=self.s['functions'][0];foot.update(stock_sha256='b'*64)
        del foot['features']
        with self.assertRaises(ValueError):self.bank()
        del self.options['connector']['stop']
        self.s['machine']['tolerances']['printed']=.1
        self.assertEqual(self.first()['synthesis']['interfaces']['joint']['fit']['budget']['terms'],['stock','printed'])
        del self.fit['inner_mm']
        self.fit.update(inner_range_mm=[4.2,4.9])
        with self.assertRaises(ValueError):self.bank()

    def test_stop_and_guide_conflicts(self):
        self.stop['release_mm']=1.
        self.assertIn('stop_release',self.conflicts())
        self.stop.update(release_mm=1.5,lead_in_mm=.02)
        self.assertIn('guide_capture',self.conflicts())

    def test_dfa_priorities_change_choice(self):
        self.j['methods'].append('screw')
        self.options['screw']=dict(quantity=1,tools=['hex'],flip=True)
        self.s['priority']=['operations']
        self.assertEqual(self.first()['methods']['joint'],'screw')
        self.s['priority']=['flips']
        self.assertEqual(self.first()['methods']['joint'],'connector')
        self.options['screw']['quantity']=False
        with self.assertRaises(ValueError):self.bank()

    def test_order_allows_declared_range_not_arbitrary_edits(self):
        self.options['connector']['fit_ids']=['site1','site2']
        doc=dfam.decide(self.s,dict(foot='A',guide='B'))
        row=doc['selection']
        case=dict(dfam=doc,fits=[dict(id=k,parts=['A','B'],model='pair',values_mm=[4.62,4.],
                  min_mm=.05,max_mm=.95) for k in ('site1','site2')])
        self.assertEqual(synthesis.validate_order(case,row),[])
        for diff in [dict(parts=['B','A']),dict(parts=['A']),dict(values_mm=[4.9,4.05]),
                     dict(values_mm=[5.,4.]),dict(min_mm=.01),dict(max_mm=1),dict(features=[])]:
            test=deepcopy(case);test['fits'][1].update(diff)
            self.assertEqual(synthesis.validate_order(test,row)[0]['code'],'dfam.fit_binding')
        case['fits'][1]['values_mm'][0]=4.25
        self.assertEqual(synthesis.validate_order(case,row),[])
        facts=fits.check(case,dict(parts={k:dict(stock=False)for k in 'AB'},profile=self.s['machine']))
        self.assertIn('fit.margin',[f['code']for f in facts])
        case['fits'].pop()
        self.assertEqual(synthesis.validate_order(case,row)[0]['target'],'site2')

    def test_fit_multiplicity(self):
        for values in [['site'],['same','same'],['','site2']]:
            self.options['connector']['fit_ids']=values
            with self.assertRaises(ValueError):self.bank()

    def test_tool_changes_and_service(self):
        self.s['functions'].append(dict(id='cap',role='cover',material='PETG',box_mm=[[0,0,28],[35,22,33]],up=['+Z']))
        self.s['interfaces'].append(dict(id='close',pair=['guide','cap'],moving=False,service=False,methods=['screw']))
        self.options['connector'].update(tools=['jig'],hold=True)
        row=self.first()
        self.assertEqual(row['cost']['tool_changes'],1)
        self.assertEqual(row['cost']['operations'],6)
        self.assertEqual(row['cost']['service_operations'],5)
        self.s['synthesis']['interfaces']['close']={'screw':{'tools':['jig']}}
        self.assertEqual(self.first()['cost']['tool_changes'],0)

    def snap(self):
        self.options.clear()
        self.j['methods']=['snap']
        self.options['snap']=dict(snap=dict(stem_mm=4,throat_mm=4.5,hook_mm=.65,beam_mm=12,
            slot_mm=2,slot_margin_mm=.15,allowable_strain=.02,set_mm=.05,min_engagement_mm=.15,release_mm=1))
        return self.options['snap']['snap']

    def test_snap_dimensions(self):
        q=self.snap()
        r=self.first()['synthesis']['interfaces']['joint']['snap']
        self.assertEqual(r['receiver']['pocket_min_mm'],5.6)
        self.assertEqual(r['travel_per_arm_mm'],.55)
        self.assertEqual(r['screen']['slot_residual_mm'],.65)
        self.assertEqual(r['estimate_status'],'unknown')
        self.assertIn('joint/material_test',self.first()['pending'])
        q['beam_mm']=4
        self.assertIn('joint/nonlinear_check',self.first()['pending'])

    def test_snap_conflicts(self):
        for k,v,why in [('slot_mm',1,'snap_limits'),('set_mm',.2,'snap_limits'),
            ('allowable_strain',.001,'snap_limits'),('release_mm',.1,'snap_release'),
            ('throat_mm',4.2,'snap_guide'),('hook_mm',.1,'snap_engagement')]:
            self.snap()[k]=v
            self.assertIn(why,self.conflicts(),k)

    def test_roof_changes_only_adverse_pose(self):
        self.s['functions'][0]['features']=[dict(id='rib',kind='roof',axis='Z',down='-Z',functional=False,
            loaded=False,access=False,relief=True)]
        self.s['functions'][0]['up']=['+Z']
        q=dict(span_mm=8.1,angle_deg=45,available_mm=4.2)
        self.s['synthesis']['roofs']={'foot/rib':q}
        r=self.first()['synthesis']['roofs']['foot/rib']
        self.assertEqual(r['rise_mm'],4.2)
        q['available_mm']=4.1
        self.assertEqual(self.bank()['status'],'no_candidate')
        self.assertIn('relief_space',self.bank()['reasons'])
        self.s['functions'][0]['up'].append('-Z')
        self.assertEqual(self.first()['synthesis']['roofs'],{})
        self.s['functions'][0]['features'][0]['functional']=True
        with self.assertRaises(ValueError):self.bank()


if __name__=='__main__':unittest.main()
