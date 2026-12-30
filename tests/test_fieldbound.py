"""Small C3D10 fixtures, no external solver or robot files."""
import gzip,hashlib,sys,tempfile,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import fieldbound as fb
from simplecam.common import sha


class FieldEnvelope(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        d=self.d=Path(temp.name)
        ids=np.arange(1,11)
        v=np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]],float)
        self.xyz=np.vstack([v,*[(v[i]+v[j])/2 for i,j in fb.EDGES]])
        self.conn=np.arange(10).reshape(1,10)
        self.u=np.zeros_like(self.xyz)
        self.u[[0,4],0]=1.
        self.u[2,2]=.4
        self.m=dict(node_ids=ids,xyz=self.xyz,element_ids=np.array([55]),connectivity=self.conn+1,element_min_det_jac=np.array([.5]))
        np.savez(d/'mesh.npz',**self.m)
        np.savez(d/'fields.npz',node_ids=ids,displacements=self.u)
        inp='*NODE,NSET=NALL\n'+''.join('%d,%g,%g,%g\n'%(i,*v)for i,v in zip(ids,self.xyz))
        inp+='*ELEMENT,TYPE=C3D10,ELSET=EALL\n55,1,2,3,4,5,6,7,8,9,10\n*END\n'
        (d/'job.inp').write_bytes(inp.encode())
        dat=('displacements (vx,vy,vz) for set NALL and time 1\n\n'+
            ''.join('%d %g %g %g\n'%(i,*u)for i,u in zip(ids,self.u))+'\n').encode()
        (d/'job.dat.gz').write_bytes(gzip.compress(dat))
        ref=lambda s:dict(file=s,sha256=sha(d/s))
        self.rec=dict(input=ref('job.inp'),dat=ref('job.dat.gz'),mesh=ref('mesh.npz'),fields=ref('fields.npz'),mesh_size_mm=1)
        h=self.rec['input']['sha256']
        self.level=dict(input_sha256=h,mesh_size_mm=1,
            mesh=dict(element_count=1,node_count=10,element_type='C3D10',mesh_size_mm=1,min_sampled_jacobian=.3,
                      high_order_quality=dict(minimum_adaptive_jacobian=.5),geometry=dict(geometry_sha256='a',units='mm')),
            solver=dict(returncode=0,analysis_type='static',input_sha256=h,dat_sha256=hashlib.sha256(dat).hexdigest()),
            results=dict(max_displacement_node=1,max_displacement_location_mm=[0]*3,max_displacement_mm=1,
                         max_displacement_vector_mm=[1,0,0],force_balance_relative_error=0,moment_balance_relative_error=0))

    def read(self,rotation=np.eye(3)):
        return fb._level(self.level,self.rec,self.d,rotation,0,'a',.0005)

    def test_quadratic_interior_and_frame(self):
        # On edge (0,1), u(1/4) = 1.125 exceeds every nodal displacement.
        value=self.read()
        self.assertEqual(value['axial_mm'],1.5)
        self.assertGreaterEqual(value['axial_mm'],1.125)
        other=self.read(np.array([[0,0,1],[0,1,0],[-1,0,0]]))
        self.assertEqual(other['transverse_mm'],1.5)
        self.assertEqual(other['axial_mm'],value['transverse_mm'])

    def test_hidden_vector_tamper_new_outer_digest(self):
        self.u[6,2]=.1
        np.savez(self.d/'fields.npz',node_ids=np.arange(1,11),displacements=self.u)
        self.rec['fields']['sha256']=sha(self.d/'fields.npz')
        with self.assertRaisesRegex(ValueError,'solver rows'):self.read()

    def test_midpoint_permutation_new_outer_digest(self):
        self.m['connectivity'][0,[8,9]]=self.m['connectivity'][0,[9,8]]
        np.savez(self.d/'mesh.npz',**self.m)
        self.rec['mesh']['sha256']=sha(self.d/'mesh.npz')
        with self.assertRaisesRegex(ValueError,'solver rows'):self.read()

    def test_convergence_for_components_not_just_magnitude(self):
        rows=[dict(self.read(),mesh_size_mm=h)for h in [3,2,1]]
        fb._converged(rows,.02)
        rows[1]['transverse_mm']*=.5
        with self.assertRaisesRegex(ValueError,'transverse'):fb._converged(rows,.02)

    def test_missing_scope_and_level(self):
        with self.assertRaises(ValueError):fb._converged([self.read()]*2,.02)
        with self.assertRaises(ValueError):fb.projected({},dict(root=self.d),'arm','Z')
        with self.assertRaises(ValueError):fb.projected({},dict(root=self.d),'arm','Q')
        self.rec['mesh_size_mm']=2
        with self.assertRaisesRegex(ValueError,'level'):self.read()

    def test_inconsistent_peak(self):
        self.level['results']['max_displacement_mm']=.9
        with self.assertRaisesRegex(ValueError,'nodal maximum'):self.read()

    def test_intermediate_and_curved_coordinates_are_included(self):
        u=np.tile([4.,0,0],(10,1))
        region=np.array([[2.,0.,0.],[2.1,.1,.1]])
        value=fb._envelope(u,self.conn,2,self.xyz,region)
        self.assertEqual(value['local']['transverse_mm'],4)
        self.assertEqual(value['selected_elements'],1)
        with self.assertRaisesRegex(ValueError,'no possible element'):
            fb._envelope(u,self.conn,2,self.xyz,region+10)
        # A curved edge can enter the selection even though all nodes lie outside it.
        self.xyz[[0,4],0]=1
        self.xyz[1,0]=0
        value=fb._envelope(u*0,self.conn,2,self.xyz,np.array([[1.10,0,0],[1.15,.1,.1]]))
        self.assertEqual(value['selected_elements'],1)

    def test_incomplete_local_convergence_keeps_global(self):
        rows=[dict(self.read(),mesh_size_mm=h,local=dict(transverse_mm=v))
              for h,v in [(3,0.01),(2,0.0103),(1,0.0104)]]
        with self.assertRaisesRegex(ValueError,'local transverse'):fb._converged(rows,.02)
        for row in rows:row.pop('local')
        fb._converged(rows,.02)

    def test_translation_of_reference_box(self):
        v=fb._level(self.level,self.rec,self.d,np.eye(3),2,'a',.0005,
                    np.array([[9,-2,-2],[11,2,2]]),np.array([10,0,0]))
        self.assertEqual(v['selected_elements'],1)
