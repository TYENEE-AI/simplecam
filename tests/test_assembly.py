"""Scoped assembly regressions. Run python -B tests/test_assembly.py from SimpleCAM."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.assembly import check, layout_digest, report_digest
from simplecam.common import sha
from simplecam.geometry import sweep

Z = [0,0,0]
I = [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]


def part(name,x):
    return dict(id=name,stock=False,aabb_mm=[[x,0,0],[x+1,1,1]],geometry='box',
                matrix_mm=I,sha256='b'*64)


def move(name,method,initial):
    return dict(ids=[name],method=method,waypoints_mm={name:[initial,Z]})


def run(parts,**recipe):
    ctx = dict(parts={p['id']:p for p in parts},root=Path.cwd())
    return {r['code']:r['status'] for r in check({'assembly':recipe},ctx)}


class Assembly(unittest.TestCase):
    def setUp(self):
        self.parts = [part('frame',0),part('piece',-3)]
        self.base = move('frame','base',Z)
        self.slide = move('piece','rigid',[6,0,0])

    def test_endpoints_clear_but_middle_blocked_then_route_around(self):
        moves = [self.base,self.slide]
        self.assertEqual(run(self.parts,moves=moves)['path.collision'],'blocked')
        self.slide['waypoints_mm']['piece'] = [[6,2,0],[0,2,0],Z]
        self.assertEqual(run(self.parts,moves=moves)['path.sweep'],'pass')

    def test_boxes_only_give_candidate_without_solid_declaration(self):
        del self.parts[0]['geometry']
        self.assertEqual(run(self.parts,moves=[self.base,self.slide])['path.collision'],'unknown')

    def test_synchronous_opposed_insertion(self):
        group = dict(ids=['frame','piece'],method='rigid',
                     waypoints_mm={'frame':[[-3,0,0],Z],'piece':[[3,0,0],Z]})
        self.assertEqual(run(self.parts,moves=[group])['path.collision'],'blocked')

    def test_order_and_unverified_supply(self):
        moves = [self.base, move('piece','stock',[-1,0,0])]
        states = run(self.parts,moves=moves,precedes=[[1,2],[2,1]])
        self.assertEqual(states['order.cycle'],'blocked')
        self.assertEqual(states['supply.unverified'],'unknown')

    def test_captive_start_and_snap_overstrain(self):
        self.parts[0]['aabb_mm'] = [[-5,-5,-5],[5,5,5]]
        del self.parts[0]['geometry']
        link = dict(id='catch',kind='snap',parts=['frame','piece'],deflection_mm=2,allowable_mm=1)
        result = run(self.parts,moves=[self.base,self.slide],links=[link])
        self.assertEqual(result['path.approach'],'unknown')
        self.assertEqual(result['joint.snap'],'blocked')

    def test_fixture_name_never_sets_tool_size(self):
        for name in ['one','renamed']:
            m = [self.base,move(name,'thread',[-2,0,0])]
            tools = {name:dict(diameter_mm=4.5,access_mm=4)}
            self.assertEqual(run([self.parts[0],part(name,-3)],tools=tools,moves=m)['tool.access'],'blocked')

    def test_resigned_driver_omission(self):
        m = [self.base,move('piece','thread',[-2,0,0])]
        groups = [dict(step=n,fixture_step=None,installed=n-1,moving=1,rigid_equal_velocity_pairs=0,
                       opposed_velocity_sweeps=0,untested_internal_stock_assembly=False,
                       tool_envelopes=[] if n==1 else ['piece']) for n in [1,2]]
        e = dict(moves=m,sha256={p['id']:p['sha256'] for p in self.parts},layout_sha256=layout_digest(self.parts),
                 checks=1,group_checks=groups,driver_checks=['piece'],driver_diameter_mm={'piece':4.5},
                 contacts=[],issues=[])
        e['report_sha256'] = report_digest(e)
        recipe = dict(moves=m,evidence=e,tools={'piece':dict(diameter_mm=4.5)})
        self.assertEqual(run(self.parts,**recipe)['tool.access'],'pass')
        e['driver_checks'] = []
        e['report_sha256'] = report_digest(e)
        result = run(self.parts,**recipe)
        self.assertEqual(result['tool.access'],'unknown')
        self.assertEqual(result['tool.coverage'],'unknown')
        self.parts[0]['matrix_mm'] = [[1,0,0,9],*I[1:]]
        self.assertEqual(run(self.parts,**recipe)['assembly.input'],'unknown')

    def test_zero_capture_and_disjoint_pairs(self):
        link = dict(id='join',kind='seat',parts=['piece','frame'],engagement_mm=0,min_engagement_mm=.4)
        self.assertEqual(run(self.parts,links=[link])['joint.seat'],'blocked')
        link['engagement_mm'] = .6
        second = dict(link,id='second',parts=['d','e'])
        result = run(self.parts+[part('d',8),part('e',9)],links=[link,second])
        self.assertEqual(result['joint.disconnected'],'unknown')

    def test_post_installation_motion(self):
        m = dict(id='lift',axis='X',required_range=[0,4],waypoints_mm={'piece':[Z,[6,0,0]]})
        self.assertEqual(run(self.parts,motions=[m])['path.collision'],'blocked')
        m['waypoints_mm']['piece'] = [Z,[1,0,0]]
        self.assertEqual(run(self.parts,motions=[m])['motion.range'],'blocked')
        m['waypoints_mm']['piece'] = [Z,Z]
        self.assertEqual(run(self.parts,motions=[m])['assembly.input'],'unknown')

    @unittest.skipUnless(importlib.util.find_spec('build123d'),'optional CAD environment')
    def test_real_step_bore_and_off_axis_intrusion(self):
        import build123d as bd
        with tempfile.TemporaryDirectory() as td:
            parts = {}
            for k,s in {'plate':bd.Box(10,10,1)-bd.Cylinder(2,4),'pin':bd.Cylinder(1,1)}.items():
                path = Path(td)/(k+'.step')
                bd.export_step(s,path)
                parts[k] = dict(file=path.name,sha256=sha(path),matrix_mm=I)
            path = {'pin':[[0,0,5],[0,0,-5]]}
            self.assertEqual(sweep(parts,path,['plate'],td),[])
            parts['pin']['matrix_mm'] = [[1,0,0,3.5],*I[1:]]
            self.assertGreater(sweep(parts,path,['plate'],td)[0]['witness']['common_mm3'],3)
            # A fully enclosed solid has positive *boundary* distance despite being inside.
            from simplecam.geometry import refine
            self.assertEqual(refine(bd.Box(1,1,1),bd.Box(3,3,3),Z,[.1,0,0],(0,1))[0],'blocked')


if __name__=='__main__':
    unittest.main()
