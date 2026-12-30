"""Synthetic joining cases; no external files or customer builds."""
from copy import deepcopy
from pathlib import Path
import unittest,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import joining
from simplecam.common import digest,key_by_id


class Joining(unittest.TestCase):
    def setUp(self):
        self.lib=joining.catalogue()
        self.op=dict(id='mount',parts=['base','lid'],kind='other')
        self.r={}
        self.case=dict(parts=[dict(id=k,material='A',stock=False)for k in self.op['parts']],
                     assembly=dict(links=[self.op]),joining=dict(interfaces={'mount':self.r}))
    def run_one(self,**extra):
        before=deepcopy(self.case)
        t=joining.analyze(self.case,dict(parts=key_by_id(self.case['parts']),profile={'usable_mm':[100]*3},**extra))
        self.assertEqual(self.case,before)
        self.assertFalse(t['physical_release'])
        self.tasks=t['requests']
        self.d=t['decisions'][0]
        self.c={v['code']:v for v in self.d['checks']}
        self.choices=self.d['alternatives']
        self.assertEqual(len(self.choices),6)
        return self.d['recommendation']
    def facts(self,method):
        self.r.setdefault('facts',{}).update({k:True for k in self.lib['methods'][method]['requires']})

    def test_merge_and_different_materials(self):
        self.facts('integral')
        self.r.update(serviceable=False,relative_motion=False,combined_bounds_mm=[30,10,10])
        self.assertEqual(self.run_one(),'integral')
        self.r['combined_bounds_mm'][0]=110
        self.assertIsNone(self.run_one())
        self.assertEqual(self.choices['integral']['status'],'excluded')
        self.r['combined_bounds_mm'][0]=30
        self.case['parts'][1].update(material='B')
        self.assertIsNone(self.run_one())
        self.case['parts'][1].update(material='A',stock=True)
        self.assertIsNone(self.run_one())
        self.assertEqual(self.choices['integral']['status'],'excluded')

    def test_moving_connection_respects_fit_and_kinematics(self):
        self.test_merge_and_different_materials()
        self.case['parts'][1]['stock']=False
        self.case.update(fits=[dict(id='bearing',parts=self.op['parts'],model='pair',kind='rotate')])
        self.facts('connector')
        self.assertIsNone(self.run_one())
        self.assertTrue(self.d['relative_motion'])
        self.assertEqual(self.choices['adhesive']['status'],'excluded')
        self.r['facts']['preserves_motion']=True
        self.assertEqual(self.run_one(),'connector')
        del self.case['fits']
        self.case['codesign']=dict(kinematics=dict(motions=[dict(id='M',joints=[dict(id='j',parts=['lid'])])]))
        self.assertEqual(self.run_one(),'connector')

    def test_screw_tool_and_length(self):
        self.case['parts'].append(dict(id='bolt',stock=True))
        self.op.update(kind='thread',bolt='bolt',parts=['base','lid','bolt'])
        self.case['assembly']['tools']={'bolt':dict(diameter_mm=4,access_mm=4)}
        self.r.update(facts=dict(seat_access=True,thread_match=True,entry_access=True),
            stack_mm=[2],end='blind',min_bottom_mm=.4,hole_depth_mm=6,min_engagement_mm=2,
            length_mm=6,female_thread_mm=5)
        self.assertIsNone(self.run_one())
        self.assertEqual(self.c['join.service']['status'],'blocked')
        self.case['assembly']['tools']['bolt']['access_mm']=4.5
        self.assertEqual(self.run_one(),'screw')
        self.r['length_mm']=8
        self.assertIsNone(self.run_one())
        self.assertIn('bottom',self.d['hardware']['thread_chain']['issues'])

    def test_tool_path_overrides_static_declaration(self):
        self.op.update(kind='thread',bolt='bolt',parts=['base','lid','bolt'])
        self.case['parts'].append(dict(id='bolt',stock=True))
        self.facts('screw')
        self.r['facts']['entry_access']=True
        self.case['assembly']['tools']={'bolt':dict(diameter_mm=3,access_mm=5)}
        for state in ['unknown','blocked']:
            tool=dict(target='bolt',code='tool.access',status=state)
            self.assertIsNone(self.run_one(findings=[tool]))
            self.assertEqual(self.c['join.service']['status'],state)
        connections=dict(links={'mount':dict(paths=[dict(kind='driver',status='blocked')])})
        self.assertIsNone(self.run_one(results={'connections':connections}))
        self.assertEqual(self.c['join.service']['status'],'blocked')

    def test_twin_arms(self):
        self.op['kind']='snap'
        self.facts('snap')
        self.r['facts']['lock_verified']=True
        self.r.update(slot_mm=[1,1.1],beam_mm=20,thickness_mm=1.5,deflection_mm=.6,
            allowable_strain=.015,engagement_mm=.6,min_engagement_mm=.25,
            evidence_id='test',slot_margin_mm=.12)
        self.assertIsNone(self.run_one())
        self.assertEqual(self.c['join.snap']['status'],'blocked')
        x=self.c['join.snap']['values']
        self.assertEqual(x['per_arm']['issues'],[])
        self.assertAlmostEqual(x['minimum_slot_mm'],1.32)
        self.assertEqual(self.tasks[0]['lower_mm'],1.32)
        self.assertIsNone(self.tasks[0]['part'])
        self.r['slot_part']='lid'
        self.run_one()
        self.assertEqual(self.tasks[0]['part'],'lid')
        self.r['slot_mm']=[1.35,1.4]
        self.assertEqual(self.run_one(),'snap')
        self.assertFalse(self.tasks)
        self.r['arm_travel_mm']=[.6,.75]
        self.assertIsNone(self.run_one())
        self.r['simultaneous']=False
        self.run_one()
        self.assertEqual(self.c['join.snap']['status'],'unknown')
        del self.r['slot_mm']
        self.run_one()
        self.assertEqual(self.c['join.snap']['status'],'unknown')

    def test_independent_of_link_name_and_specs(self):
        self.op['kind']='snap'
        self.case['closure']=dict(connections=dict(specs={'mount':dict(arm_count=2,slot_mm=.8,
            deflection_mm=.55,slot_margin_mm=.1)}))
        self.run_one()
        self.assertEqual(self.c['join.snap']['status'],'blocked')
        self.op['parts']=['lid']
        self.r.clear()
        self.assertIsNone(self.run_one())

    def test_bayonet(self):
        self.op['kind']='bayonet'
        self.facts('bayonet')
        self.r.update(serviceable=True,lead_in_mm=[.4,.6],misalignment_mm=.3,self_locating=True,
                      reverse_possible=False,error_proof_required=True)
        self.r['facts'].update(lock_verified=True,release_access_verified=True)
        self.assertEqual(self.run_one(),'bayonet')
        self.r['misalignment_mm']=.45
        self.assertIsNone(self.run_one())
        self.assertEqual(self.c['join.guide']['status'],'blocked')
        self.r.update(misalignment_mm=.2,reverse_possible=True)
        self.run_one()
        self.assertEqual(self.c['join.guide']['status'],'blocked')
        self.r.update(reverse_possible=False)
        self.r['facts']['release_access_verified']=False
        self.run_one()
        self.assertEqual(self.c['join.service']['status'],'blocked')
        self.r['facts']['lock_verified']=False
        self.run_one()
        self.assertEqual(self.c['join.lock']['status'],'blocked')

    def test_adhesive_exception_only(self):
        self.op.update(kind='adhesive',surface='rim',exception='no room for detachable hardware')
        self.facts('adhesive')
        self.r.update(serviceable=False,relative_motion=False,owner='designer',bond_process='procedure-12',bond_test_id='test-12')
        self.r['facts']['no_squeeze_interference']=True
        self.assertIsNone(self.run_one())  # unknown alternatives are not rejected alternatives
        self.r.update(excluded=dict(integral='different feedstock',snap='no relief',
            bayonet='no rotation',connector='no clearance',screw='no screw boss'))
        self.assertEqual(self.run_one(),'adhesive')
        self.assertEqual(self.c['join.bond']['status'],'warning')
        self.r.update(serviceable=True)
        self.assertIsNone(self.run_one())
        self.assertEqual(self.c['join.bond']['status'],'blocked')
        self.r.update(serviceable=False)
        del self.r['excluded']['connector']
        self.facts('connector')
        self.assertEqual(self.run_one(),'connector')
        self.assertEqual(self.c['join.bond']['status'],'blocked')

    def test_priorities_cannot_override_adhesive_gate(self):
        self.r['parts']=self.op['parts']
        self.case.pop('assembly')
        self.facts('connector');self.facts('bayonet');self.r['facts']['lock_verified']=True
        self.assertEqual(self.run_one(),'bayonet')
        self.case['joining']['priority']=list(reversed(self.lib['priority']))
        self.assertEqual(self.run_one(),'connector')
        self.case['joining']['priority'].insert(0,'adhesive')
        with self.assertRaises(ValueError):self.run_one()

    def test_unbound_member(self):
        self.op['parts']=['lid']
        self.facts('connector')
        self.case['fits']=[dict(id='existing',model='pair',kind='thread',parts=['lid','base'],values_mm=[3.4,3])]
        self.assertIsNone(self.run_one())
        self.assertEqual(self.d['investigate'],'screw')
        self.assertEqual(self.d['related'],{'fit/existing':'screw'})

    def test_screw_reference_and_scope(self):
        ref=joining.lookup(self.lib,thread='M3')
        self.assertEqual((ref['pitch_mm'],ref['clearance_mm']),(.5,3.4))
        self.r['hardware']=dict(thread='M3',pitch_mm=.4,clearance_hole_mm=3.4)
        self.run_one()
        self.assertEqual(self.c['join.thread']['status'],'blocked')
        self.r['hardware'].update(pitch_mm=.5)
        self.run_one()
        self.assertEqual(self.c['join.thread']['status'],'pass')
        self.r['hardware'].update(insert='RX-M2x4')
        self.run_one()
        self.assertEqual(self.c['join.thread']['status'],'blocked')

    def test_inserts_boss_eccentricity(self):
        self.r['hardware']=s=dict(insert='RX-M3x5.7',pitch_mm=.5,depth_mm=6.6,pilot_mm=[3.98,4.02],
             boss_od_mm=[7.2,7.6],eccentricity_mm=.08,thermoplastic=True)
        self.run_one()
        for k in ('join.boss','join.insert'):self.assertEqual(self.c[k]['status'],'blocked')
        self.assertAlmostEqual(self.d['hardware']['boss']['min_boss_od_mm'],7.38)
        self.assertEqual({t['field']:t['lower_mm'] for t in self.tasks},{'depth_mm':6.7,'boss_od_mm':7.38})
        s.update(depth_mm=6.7,boss_od_mm=[7.4,7.6])
        self.run_one()
        self.assertEqual(self.c['join.boss']['status'],'pass')
        self.assertEqual(self.c['join.insert']['status'],'unknown')
        s.update(qualified_pilot_mm=[3.95,4.04],qualification_id='test-only')
        self.run_one()
        self.assertEqual(self.c['join.insert']['status'],'pass')

    def test_dimension_class_boundary(self):
        f=self.r['hardware']=dict(fit=dict(nominal_mm=6,hole_mm=[6,6.012],shaft_mm=[5.988,5.996],**{'class':'H7/g6'}))
        self.run_one()
        self.assertEqual(self.c['join.fit']['status'],'pass')
        self.assertEqual(self.d['hardware']['fit']['clearance_mm'],[.004,.024])
        f['fit'].update(shaft_mm=6)
        self.run_one()
        self.assertEqual(self.c['join.fit']['status'],'blocked')
        with self.assertRaises(ValueError):joining.shaft_limits(self.lib,21,'H7/g6')

    def test_catalogue_extensions(self):
        x=dict(inserts={'custom':dict(thread='M3',length_mm=5,pilot_mm=4.1,min_depth_mm=6,
                                       min_wall_mm=1.5,sources=['test'])})
        with self.assertRaises(ValueError):joining.catalogue(x)
        x.update(sources=dict(test=dict(title='real drawing required',reference='test-only',revision='v1')))
        lib=joining.catalogue(x)
        self.assertNotEqual(digest(lib),digest(self.lib))
        self.assertEqual(joining.lookup(lib,insert='custom')['pilot_mm'],4.1)
        x['inserts']['RX-M3x5.7']=x['inserts']['custom']
        with self.assertRaises(ValueError):joining.catalogue(x)
