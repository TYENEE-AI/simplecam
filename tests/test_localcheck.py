"""Real B-rep inputs for the local STEP sampling stage."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
import build123d as bd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.common import digest,sha
from simplecam.localcheck import analyze

IDENTITY = [[1,0,0],[0,1,0],[0,0,1]]
TURN_Y = [[0,0,1],[0,1,0],[-1,0,0]]


class LocalCheck(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.step'
        self.part = dict(id='part',rotation=IDENTITY,file=self.path.name)
        profile = dict(process='fdm',layer_mm=.2,wall_screen_mm=.8,floor_screen_mm=.4)
        self.ctx = dict(root=self.path.parent,parts={'part':self.part},profile=profile)
        self.case = dict(closure=dict(localcheck=dict(parts=['part'],grid=12)))

    def check(self, shape=None):
        if shape is not None:
            bd.export_step(shape,self.path)
            self.part['sha256'] = sha(self.path)
        data = analyze(self.case,self.ctx)
        digest(data)
        return data

    def test_print_pose_controls_wall_vs_floor(self):
        self.part['matrix_mm'] = [r+[0] for r in TURN_Y]+[[0,0,0,1]]
        flat = self.check(bd.Box(10,8,.6))
        self.assertEqual(flat['status'],'pass')
        self.assertAlmostEqual(flat['parts'][0]['Z']['minimum_mm'],.6)
        self.part['rotation'] = TURN_Y
        side = self.check()
        self.assertEqual(side['status'],'warning')
        self.assertEqual(side['summary']['thin'],12**2)
        x = side['parts'][0]['X']
        self.assertAlmostEqual(x['minimum_mm'],.6)
        self.assertAlmostEqual(x['span_mm'][1][0]-x['span_mm'][0][0],.6)

    def test_sealed_void_and_layer_start(self):
        data = self.check(bd.Box(10,10,10)-bd.Box(4,4,4))
        self.assertEqual(data['status'],'unknown')
        part = data['parts'][0]
        self.assertEqual(part['inner_shells'],1)
        self.assertGreater(part['isolated_starts'],0)
        self.assertTrue(0<part['occluded']<=16)
        for sample in part['probes']:
            self.assertEqual(sample['layer'],36)
            self.assertAlmostEqual(sample['surface_mm'][2],2.)
            self.assertEqual(sample['open_rays'],[])

    def test_open_tunnel_is_not_a_tool_clearance_pass(self):
        data = self.check(bd.Box(10,10,10)-bd.Box(12,4,4))
        self.assertEqual(data['status'],'unknown')
        part = data['parts'][0]
        self.assertEqual(part['inner_shells'],0)
        self.assertGreater(part['raised_starts'],0)
        self.assertEqual(part['occluded'],0)
        self.assertEqual(len(part['probes']),16)
        for sample in part['probes']:
            self.assertEqual(sample['open_rays'],['+X','-X'])

    def test_too_thin_for_layer_centers(self):
        data = self.check(bd.Box(10,10,.05))
        self.assertEqual(data['status'],'unknown')
        self.assertEqual(data['parts'][0]['missed_intervals'],12**2)

    def test_stale_geometry_and_missing_pose(self):
        self.check(bd.Box(2,2,2))
        self.part['sha256'] = '0'*64
        self.assertEqual(self.check()['status'],'unknown')
        self.part.pop('rotation')
        self.assertEqual(self.check(bd.Box(2,2,2))['summary']['checked'],0)

    def test_input_budget_and_process(self):
        self.ctx['profile']['process'] = 'cnc'
        self.assertEqual(self.check()['status'],'unknown')
        self.case['closure']['localcheck']['grid'] = 9999
        with self.assertRaises(ValueError):
            self.check()

    def test_double_landing_and_bridge_direction(self):
        cfg=self.case['closure']['localcheck']
        cfg.update(anchor_mm=2.8,bridge_max_mm=3.9)
        z=self.check(bd.Box(10,10,10)-bd.Box(12,4,4))
        b=z['parts'][0]['bridges']
        self.assertEqual(b['over_limit'],b['tested'])
        self.assertGreater(b['with_two_lands'],0)
        self.assertTrue(all(q['axis']=='Y' and abs(q['span_mm']-4)<1.e-6 for q in b['samples']))
        cfg.update(anchor_mm=3.1)
        b=self.check()['parts'][0]['bridges']
        self.assertEqual(b['with_two_lands'],0)
        self.assertGreater(b['without_proven_lands'],0)

    def test_cantilever_does_not_become_a_bridge(self):
        shape=bd.Box(10,10,10)-bd.Pos(3,0,-2)*bd.Box(10,12,10)
        b=self.check(shape)['parts'][0]['bridges']
        self.assertGreater(b['tested'],0)
        self.assertEqual(b['with_two_lands'],0)
        self.assertIsNone(b['over_limit'])

    def test_finite_tool_radius_cannot_pass_a_clear_ray(self):
        self.case['closure']['localcheck']['tool_diameter_mm']=4.1
        data=self.check(bd.Box(10,10,10)-bd.Box(12,4,4))
        self.assertEqual(data['summary']['occluded'],0)
        self.assertEqual(data['summary']['tool_no_exit'],16)
        self.case['closure']['localcheck']['tool_diameter_mm']=.4
        self.assertEqual(self.check()['summary']['tool_no_exit'],0)

    def test_hole_subtracts_contact_area_not_support_hull(self):
        bed=self.check(bd.Cylinder(4,2)-bd.Cylinder(2,3))['parts'][0]['footprint']
        self.assertAlmostEqual(bed['area_mm2'],12*3.141592653589793,places=5)
        self.assertAlmostEqual(bed['margin_mm'],4,places=2)
        self.case['closure']['localcheck'].update(min_bed_mm2=40,direct_bed=True)
        self.assertEqual(self.check()['status'],'blocked')

    def test_no_planar_contact_and_static_imbalance(self):
        cfg=self.case['closure']['localcheck']
        cfg['direct_bed']=True
        z=self.check(bd.Sphere(2))
        self.assertEqual(z['parts'][0]['footprint']['status'],'blocked')
        lean=bd.Box(2,2,2)+bd.Pos(4,0,1.5)*bd.Box(10,3,2)
        bed=self.check(lean)['parts'][0]['footprint']
        self.assertLess(bed['margin_mm'],0)
        self.assertEqual(bed['status'],'warning')

    def test_local_critical_datum_ignores_world_position(self):
        cfg=self.case['closure']['localcheck']
        spec=dict(id='offset',point_mm=[0,0,0],direction=[0,0,1],minimum_mm=.9)
        cfg['critical_sections']={'part':[spec]}
        self.part['rotation']=TURN_Y
        data=self.check(bd.Box(3,4,.85))
        q=data['parts'][0]['sections'][0]
        self.assertEqual(q['status'],'blocked')
        self.assertAlmostEqual(q['thickness_mm'],.85)
        self.assertAlmostEqual(q['span_mm'][1][0],.425)
        self.assertEqual(data['status'],'blocked')
        self.assertTrue(any(x.get('issue_id')=='offset' for x in data['findings']))
        spec['point_mm']=[0,0,4]
        self.assertEqual(self.check()['parts'][0]['sections'][0]['status'],'unknown')
        spec.update(point_mm=[0,0,0],direction=[.5,0,1])
        self.assertEqual(self.check()['parts'][0]['sections'][0]['status'],'unknown')

    def test_unknown_threshold_or_orphan_datum(self):
        cfg=self.case['closure']['localcheck']
        cfg['critical_sections']={'not_requested':[]}
        with self.assertRaises(ValueError):self.check()
        cfg.update(critical_sections={},tool_diameter_mm=-1)
        with self.assertRaises(ValueError):self.check()

    def test_rotated_bore_and_radial_first_layer_growth(self):
        self.case['closure']['localcheck'].update(feature_scan=True,min_bore_mm=3.8,first_layer_growth_mm=.2)
        x=self.check(bd.Box(10,10,10)-bd.Cylinder(2,12))['parts'][0]['features']
        self.assertEqual(len(x['bores']),1)
        self.assertEqual(x['square_edge_count'],5)
        self.assertAlmostEqual(x['bores'][0]['first_layer_bore_mm'],3.6)
        self.assertEqual(x['bores'][0]['flags'],['small_bore'])
        self.part['rotation']=TURN_Y
        y=self.check()['parts'][0]['features']
        self.assertEqual(y['horizontal_bores'],1)
        self.assertEqual(y['bores'][0]['flags'],['horizontal_roof'])
        self.assertNotIn('first_layer_bore_mm',y['bores'][0])
        self.assertAlmostEqual(y['square_edge_mm'],40)

    def test_pin_requires_solid_center_and_one_root(self):
        self.case['closure']['localcheck'].update(feature_scan=True,max_pin_ratio=3.)
        shape=bd.Box(10,10,3)+bd.Pos(0,0,5)*bd.Cylinder(1,10)
        x=self.check(shape)['parts'][0]['features']
        self.assertEqual(len(x['pins']),1)
        self.assertAlmostEqual(x['pins'][0]['length_diameter_ratio'],4.25)
        self.assertEqual(x['pins'][0]['flags'],['slender'])
        tube=self.check(shape-bd.Cylinder(.5,23))['parts'][0]['features']
        self.assertFalse(tube['pins'])
        self.assertEqual(tube['other_outer_cylinders'],1)

    def test_partial_arc_in_slot_never_certifies_a_bore(self):
        cfg=self.case['closure']['localcheck']
        cfg['feature_scan']=True
        shape=bd.Box(10,10,4)-bd.Pos(0,5,0)*bd.Cylinder(2,7)
        data=self.check(shape)['parts'][0]['features']
        self.assertFalse(data['bores'])
        self.assertGreater(data['partial_cylinder_faces'],0)
        cfg.update(feature_scan=False,min_pin_mm=2)
        with self.assertRaises(ValueError):self.check()
