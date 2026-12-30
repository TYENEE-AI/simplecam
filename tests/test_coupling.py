"""Isolated, synthetic CPU-only tests. Tests never launch an external solver."""
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import cae_job, coupling
from simplecam.common import digest,read,save,sha


def matrix(x=0,y=0,z=0):
    return [[1,0,0,x],[0,1,0,y],[0,0,1,z],[0,0,0,1]]


class Coupling(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.part=dict(id='slider',stock=False,geometry='box',material='test',aabb_mm=[[0,0,0],[10,10,10]])
        self.motion=dict(id='rise',parts=['slider'],unit='mm',frames=[
            dict(q=t,transforms={'slider':matrix(z=t)},values={'axle':3*t}) for t in range(3)])
        self.ctx=dict(root=self.root,out=self.root,parts={'slider':self.part},
                      kinematics=dict(motions=[self.motion],joints=[dict(id='axle',type='revolute',motion='rise')]))
        self.cfg=dict(density_g_cm3={'test':2},drives={'rise':{'limit_N':.015}},checks=[])
        self.case=dict(machine={'layer_mm':.25},codesign={'coupling':self.cfg})

    def run_case(self):
        return coupling.analyze(self.case,self.ctx)

    def test_force_from_volume_then_torque_on_another_coordinate(self):
        r=self.run_case()
        self.assertEqual(r['masses']['slider']['centroid_mm'],[5,5,5])
        self.assertEqual(r['masses']['slider']['mass_g'],2.)
        self.assertEqual(r['status'],'blocked')
        self.assertAlmostEqual(r['drives']['rise']['peak_mean'],.002*9.80665)
        self.cfg['drives']['rise']=dict(joint='axle',limit_Nmm=1,efficiency=.8,drag_Nmm=.03)
        d=self.run_case()['drives']['rise']
        self.assertEqual(d['unit'],'Nmm')
        self.assertAlmostEqual(d['peak_mean'],.002*9.80665/math.radians(3)/.8+.03)
        self.assertGreater(d['margin'],0)

    def test_deterministic_moving_mass(self):
        import math
        parts = {f'part{i}': dict(mass_g=(1000. if i==0 else .001), centroid_mm=[0,0,0])
                 for i in range(100)}
        frames = [dict(q=q,transforms={p:matrix(z=q) for p in parts}) for q in (0,1)]
        for ids in (list(parts), list(reversed(parts))):
            row = coupling.effort(dict(id='slide',unit='mm',parts=ids,frames=frames), parts, {})
            self.assertEqual(row['moving_mass_g'], math.fsum(p['mass_g'] for p in parts.values()))

    def test_full_lever_work_and_direction(self):
        self.motion.update(unit='deg',frames=[dict(q=0,transforms={'slider':matrix()}),
             dict(q=90,transforms={'slider':[[0,0,-1,0],[0,1,0,0],[1,0,0,0],[0,0,0,1]]})])
        self.cfg.update(gravity_m_s2=[0,0,0],drives={'rise':dict(forces=[
            dict(part='slider',point_mm=[20,0,0],force_N=[0,0,-2])])})
        self.assertAlmostEqual(self.run_case()['drives']['rise']['peak_mean'],40/(math.pi/2))

    def test_singular_coordinate_and_wrong_units_are_not_zero(self):
        self.cfg['drives']['rise']=dict(joint='axle',limit_N=10)
        self.assertFalse(self.run_case()['drives'])
        self.cfg['drives']['rise']=dict(joint='axle')
        self.motion['frames'][1]['values']['axle']=0
        out=self.run_case()
        self.assertFalse(out['drives'])
        self.assertEqual(out['status'],'unknown')

    def test_missing_mass_and_measured_substitution(self):
        self.part.update(stock=True,matrix_mm=matrix(x=4))
        self.cfg['density_g_cm3']={}
        self.assertFalse(self.run_case()['drives'])
        self.cfg['mass']=dict(slider=dict(mass_g=8,center_local_mm=[10,3,0],source='measurement fixture'))
        r=self.run_case()
        self.assertEqual(r['masses']['slider']['centroid_mm'],[14,3,0])
        self.ctx['previous']=dict(codesign=dict(coupling=r))
        self.cfg['mass']['slider']['mass_g']=10
        changed=self.run_case()['changed']
        self.assertAlmostEqual(changed['mass_g']['slider'],2.)
        self.assertGreater(changed['drive']['rise']['current'],changed['drive']['rise']['previous'])

    def test_placement_process_and_load_invalidate_old_screen(self):
        self.part.update(file='part.step',sha256='b'*64,rotation=matrix()[:3],matrix_mm=matrix())
        spec=dict(id='local',part='slider',condition={'load':100})
        self.cfg['checks']=[spec]
        first=cae_job.request(self.part,self.case,spec,self.root)
        for obj,key,new in [(self.part,'sha256','a'*64),(self.part,'material','polymer'),
             (self.part,'matrix_mm',matrix(y=2)),(self.part,'rotation',[]),
             (self.case['machine'],'layer_mm',.2),(spec['condition'],'load',101)]:
            old=obj[key]
            obj[key]=new
            req=cae_job.request(self.part,self.case,spec,self.root)
            self.assertNotEqual(first['scope_sha256'],req['scope_sha256'])
            with self.assertRaisesRegex(ValueError,'stale'):
                coupling.evidence(req,dict(scope_sha256=first['scope_sha256']),self.root)
            obj[key]=old
        r=self.run_case()
        self.assertEqual(read(self.root/r['requests'][0]['file']),first)
        self.assertFalse(r['deformation_mm'])

    def test_unknown_second_load_case_withholds_combined_allowance(self):
        self.part.update(file='part.step',sha256='a'*64)
        self.cfg['checks']=[dict(id=k,part='slider',condition={'fixture':k},evidence={'unit':'synthetic'})
                            for k in ('side','bend')]
        ok=dict(max_mm=.07,levels=3,status='pass',criterion='unit stub',limit_mm=.1)
        with patch.object(coupling,'evidence',side_effect=[ok,dict(ok,max_mm=.09)]):
            self.assertEqual(self.run_case()['deformation_mm'],{'slider':.09})
        with patch.object(coupling,'evidence',side_effect=[ok,ValueError('incomplete mesh')]):
            r=self.run_case()
            self.assertFalse(r['deformation_mm'])
            self.assertEqual([q['id'] for q in r['requests']],['bend'])

    def test_numerical_evidence_source_and_threshold_gates(self):
        # Synthetic parser records only. No solver claims or production files.
        root=self.root
        (root/'part.step').write_bytes(b'synthetic test only')
        h=sha(root/'part.step')
        self.part.update(file='part.step',sha256=h)
        model=dict(loads=['unit'],supports=['pad'],material={'type':'stub'},
                   mesh={'sizes_mm':[3,2,1]},criteria={'max_displacement_mm':.1})
        spec=dict(id='beam',condition=dict(model=model,regions={'loaded_face':{'key':2}}))
        req=cae_job.request(self.part,self.case,spec,root)
        interface=root/'interface.json'
        save(interface,dict(model_sha256=h,regions={'loaded_face':dict(rule={'key':2},faces=['surface'])}))
        contract={'fixture':'only'}
        criterion=dict(status='fail_under_stated_model',mesh_converged=True,equilibrium_passed=True,
                      small_response_screen_passed=True,max_displacement_mm=.2,displacement_limit_mm=.1)
        signal=dict(task_contract_sha256=digest(contract),criterion_assessments={'stiffness':criterion},
                    metrics={'max_displacement_mm':.2})
        scope=dict(task_contract_sha256=digest(contract),selected_criteria=['stiffness'],
                   status=criterion['status'],valid_for_selected_comparison=True)
        quality=dict(force_and_moment_balance_passed=True,small_response_screen_passed=True,
                     mesh_comparisons=[dict(displacement_converged=True) for _ in range(2)])
        levels=[dict(mesh_size_mm=i,results=dict(max_displacement_mm=.2,max_displacement_location_mm=[0,1,0])) for i in [3,2,1]]
        raw=dict(analysis='linear_static',source_case_sha256='c',source_files_sha256={'c':'c','model':h,'selection':sha(interface)},
                 source_step_sha256=h,source_model_sha256=h,case=model,assessment={'verification':quality},
                 levels=levels,task_contract=contract,evaluation_signal=signal,status='indeterminate',toolkit_version='test')
        def trial():
            review=root/'design-review.json'
            save(root/'analysis/signal.json',signal)
            save(root/'analysis/result.json',raw)
            save(review,dict(execution={'state':'completed'},result={'sha256':sha(root/'analysis/result.json')},
                             usage_feedback={'criterion_scope':scope},inputs={'test':'c'}))
            return coupling.evidence(req,cae_job.bind(req,interface,review),root)
        self.assertEqual(trial()['status'],'blocked')
        quality['mesh_comparisons'][0]['displacement_converged']=False
        with self.assertRaisesRegex(ValueError,'equilibrium'):trial()
        quality['mesh_comparisons'][0]['displacement_converged']=True
        model['criteria']={}
        criterion.update(status='indeterminate',utilization=None)
        scope.update(status='insufficient_evidence',valid_for_selected_comparison=False)
        raw['assessment']['allowable_displacement_mm']=None
        req=cae_job.request(self.part,self.case,spec,root)
        self.assertEqual(trial()['status'],'unknown')
        raw['source_model_sha256']='d'*64
        with self.assertRaisesRegex(ValueError,'wrong geometry'):trial()


if __name__=='__main__':
    unittest.main()
