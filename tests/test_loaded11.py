"""Geometry, field and travel regression tests. No historical robot data required."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import fieldbound, kinematics, loaded
from simplecam.common import digest


class FunctionalRegion(unittest.TestCase):
    def test_enclosure_of_interior_and_omission(self):
        # A distant element does not own the allowance, but its global norm still
        # determines the tube. A control point can be nearer than any vertex.
        x=np.zeros((3,10,3))
        x[0,:,0]=3.
        x[1,:,0]=4.
        x[1,4,0]=3.09
        x[2,:,0]=4.
        u=np.zeros_like(x)
        u[:,4,1]=[.01,.03,.10]
        q=loaded._tube([0,0,0],3,.01,[-1,1])
        nodes,proof=q(x,u,2,.10)
        self.assertEqual(proof['omitted_elements'],1)
        self.assertEqual(fieldbound._magnitudes(nodes,2)['transverse_mm'],.03)

    def test_non_z_axis_and_step_mesh_disagreement(self):
        x=np.zeros((1,10,3))
        x[:,:,1]=5
        box=loaded._tube([0,2,0],3,.01,[-2,3])
        _,proof=box(x,np.zeros_like(x),0,.1)
        self.assertAlmostEqual(proof['radial_floor_mm'],3)
        x[:,:,1]-=.02
        with self.assertRaisesRegex(ValueError,'discretisation'):box(x,x*0,0,.1)
        x[:,:,0]=5.
        with self.assertRaisesRegex(ValueError,'axial'):box(x,x*0,0,.1)

    def test_quartic_floor_is_not_a_nodal_minimum(self):
        # A chord between two points at r=5 cuts across r<5.
        x=np.array([[[3.,4.],[3.,-4.]]+[[3.,4.]]*8])
        self.assertLessEqual(loaded._radial_floor(x),3.)
        rng=np.random.default_rng(43)
        x=rng.uniform(-.2,.2,size=(4,10,2))+[4,1]
        bary=rng.dirichlet([1,1,1,1],200)
        basis=np.column_stack([bary**2,*[2*bary[:,i]*bary[:,j] for i,j in fieldbound.EDGES]])
        actual=np.linalg.norm(np.einsum('ni,kij->knj',basis,x),axis=2)
        self.assertGreater(loaded._radial_floor(x),3.)
        self.assertLessEqual(loaded._radial_floor(x),actual.min())

    def test_global_convergence_does_not_override_local_change(self):
        rows=[dict(mesh_size_mm=h,nodal_max_mm=.2,transverse_mm=.19,
                   axial_mm=.03,resultant_mm=.2,local={'transverse_mm':v})
              for h,v in [(3,.001),(2,.00103),(1,.00112)]]
        with self.assertRaisesRegex(ValueError,'local transverse'):fieldbound._converged(rows,.05)

    def test_selected_region_or_tolerance_cannot_be_supplied(self):
        for option in ('region_mm','box','tolerance','axis'):
            config=dict(fit='sliding',motion='push',**{option:True})
            result=loaded.analyze({'dfma':{'loaded':[config]}},{'stage':'check'})
            self.assertEqual(result['status'],'unknown')
            self.assertIn('only fit',result['checks'][0]['reason'])
        result=loaded.analyze({'dfma':{'loaded':[dict(fit='g',motion='s')]}},{'stage':'plan'})
        self.assertEqual(result['status'],'unknown')
        self.assertFalse(result['physical_release'])


class ShaftCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import build123d as bd
        cls.bd=bd
        cls.bore=bd.Solid.make_box(20,20,3,bd.Plane(origin=(-10,-10,0))).cut(
            bd.Solid.make_cylinder(2.3,5,bd.Plane(origin=(0,0,-1))))
        cls.pin=bd.Solid.make_cylinder(2,16,bd.Plane(origin=(0,0,-6))).fuse(
            bd.Solid.make_cylinder(6,2,bd.Plane(origin=(0,0,8))))
        cls.a=dict(center=[0,0,1.5],mm=4.6)
        cls.b=dict(center=[0,0,1.5],mm=4.)

    def test_full_range_guard(self):
        result=loaded._coverage(self.bore,self.pin,self.a,self.b,2,[-2,2],.4)
        self.assertEqual(result['outside_profile_mm3'],0)
        self.assertEqual(result['blocked_void_mm3'],0)
        with self.assertRaisesRegex(ValueError,'engagement'):
            loaded._coverage(self.bore,self.pin,self.a,self.b,2,[-5,2],.4)

    def test_parallel_protrusion_is_not_the_slider(self):
        bd=self.bd
        other=self.pin.fuse(bd.Solid.make_cylinder(.5,8,bd.Plane(origin=(4,0,1))))
        with self.assertRaisesRegex(ValueError,'off-axis'):
            loaded._coverage(self.bore,other,self.a,self.b,2,[-2,2],.4)

    def test_hidden_material_beyond_mouth(self):
        bd=self.bd
        shelf=self.bore.fuse(bd.Solid.make_box(2,5,3,bd.Plane(origin=(6,-2,-2))),
                             bd.Solid.make_box(9,5,1,bd.Plane(origin=(-1,-2,-2))))
        with self.assertRaisesRegex(ValueError,'through-bore'):
            loaded._coverage(shelf,self.pin,self.a,self.b,2,[-2,2],.4)


class MotionBinding(unittest.TestCase):
    def setUp(self):
        self.parts={'holder':{'id':'holder'},'rod':{'id':'rod'}}
        self.spec=dict(id='push',unit='mm',range=[-1,2],samples=3,
                       joints=[dict(id='joint',type='prismatic',parts=['rod'],
                                    origin_mm=[0,0,0],axis=[0,0,-1])])
        m,_=kinematics.solve(self.spec,{},[],self.parts,.02)
        self.case=dict(codesign=dict(kinematics=dict(motions=[self.spec])))
        p=dict(parts=['holder','rod'],classification='budget_exhausted',hit=None)
        self.ctx=dict(parts=self.parts,kinematics=dict(motions=[m],candidates=[]),
                      travel=dict(motions=[dict(id='push',input_sha256=digest(m),pairs=[p])]))

    def read(self,j=2):
        return loaded._motion(self.case,self.ctx,'push','holder','rod',j)[0]

    def test_signed_position_and_skew(self):
        self.assertEqual(self.read(),[-2,1])
        with self.assertRaisesRegex(ValueError,'axial'):self.read(1)

    def test_changed_relationship_or_pair(self):
        self.spec['range'][0]=-2
        with self.assertRaisesRegex(ValueError,'motion evidence'):self.read()
        self.spec['range'][0]=-1
        self.ctx['travel']['motions'][0]['pairs'][0]['hit']={'q':0}
        with self.assertRaisesRegex(ValueError,'collision'):self.read()


if __name__=='__main__':
    unittest.main()
