"""Machine-independent tests. Explicit box geometry and measured STEP data only."""
import sys, unittest, tempfile
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.common import digest,key_by_id,save,sha,read
from simplecam import kinematics,travel
from simplecam.review import evaluate

def rig(dim=1.,samples=6,delta=5.):
    a=dict(id='carrier',stock=False,geometry='box',aabb_mm=[[0,0,0],[1,1,1]],material='X')
    b=dict(id='rail',stock=True,geometry='box',aabb_mm=[[0,1+dim,0],[6,2+dim,1]])
    m=dict(id='reach',range=[0,delta],samples=samples,unit='mm',joints=[
        dict(id='feed',type='prismatic',parts=['carrier'],axis=[1,0,0])])
    return dict(schema='simplecam.case/1',project='test',revision='r',intent='slide',
        machine=dict(model='P2S',nozzle_mm=.4,layer_mm=.2,tolerances=dict(printed=.1,stock=.05,offset=.05)),
        parts=[a,b],codesign=dict(kinematics=dict(motions=[m]),travel={},planning=dict(base='rail'),
        coupling=dict(density_g_cm3={'X':1})))

def run(c,deflection=None):
    ctx=dict(parts=key_by_id(c['parts']),root=Path.cwd(),profile=c['machine'],
             coupling=dict(deformation_mm=deflection or {}))
    ctx['kinematics']=kinematics.analyze(c,ctx)
    result=travel.analyze(c,ctx)
    if not result['motions']: raise AssertionError(result['findings'])
    return result,result['motions'][0]['pairs'][0]


class Sweep(unittest.TestCase):
    def test_inside_span_clearance(self):
        c=rig(.35)
        result,row=run(c)
        self.assertEqual(row['classification'],'bounded')
        self.assertAlmostEqual(row['interval_lower_mm'],.15)
        self.assertEqual(result['status'],'pass')
        c['codesign']['travel']['minimum_mm']=.1
        _,row=run(c,{'carrier':.09})
        self.assertEqual(row['classification'],'budget_exhausted')
        self.assertAlmostEqual(row['before_deflection_mm'],.05)

    def test_nominal_overlap_and_contains(self):
        c=rig()
        c['parts'][1]['aabb_mm']=[[2.1,.2,.2],[2.9,.8,.8]]
        r,row=run(c)
        self.assertEqual(r['status'],'blocked')
        self.assertEqual(row['hit']['q'],2.)
        self.assertAlmostEqual(row['hit']['common_mm3'],.288)

    def test_hidden_contact_never_clears_on_two_endpoints(self):
        c=rig(samples=2)
        c['parts'][1]['aabb_mm']=[[2.1,.2,.2],[2.9,.8,.8]]
        r,row=run(c)
        self.assertEqual(row['classification'],'between_samples')
        self.assertIsNone(row['hit'])
        self.assertEqual(r['status'],'unknown')
        self.assertGreater(row['residual_mm'],0)
        self.assertLess(row['interval_lower_mm'],0)

    def test_cae_missing_and_threshold_modes(self):
        c=rig(.16)
        opt=c['codesign']['travel']
        opt['require_deflection']=['carrier']
        r,row=run(c)
        self.assertEqual(row['classification'],'missing_inputs')
        r,row=run(c,{'carrier':.01})
        self.assertEqual(r['status'],'warning')
        opt['enforce_budget']=True
        self.assertEqual(run(c,{'carrier':.01})[0]['status'],'blocked')
        del c['machine']['tolerances']['offset']
        self.assertEqual(run(c,{'carrier':.01})[0]['status'],'unknown')

    def test_refinement_catches_hidden_contact_or_preserves_unknown(self):
        c=rig(samples=2)
        c['parts'][1]['aabb_mm']=[[2.1,.2,.2],[2.9,.8,.8]]
        c['codesign']['travel'].update(refine_levels=4,refine_samples=2)
        r,row=run(c)
        self.assertEqual(row['classification'],'between_samples')
        self.assertEqual(r['motions'][0]['refinement']['stop'],'sample_limit')
        c['codesign']['travel']['refine_samples']=33
        r,row=run(c)
        self.assertEqual(row['classification'],'nominal_intersection')
        self.assertEqual(row['hit']['q'],2.5)
        self.assertEqual(row['initial']['classification'],'between_samples')
        self.assertEqual(r['status'],'blocked')

    def test_refinement_resolves_separated_span(self):
        c=rig(samples=2)
        c['parts'][1]['aabb_mm']=[[6.4,.4,.2],[6.9,.8,.8]]
        self.assertEqual(run(c)[1]['classification'],'between_samples')
        c['codesign']['travel'].update(refine_levels=6)
        r,row=run(c)
        self.assertEqual(row['classification'],'bounded')
        self.assertGreater(row['refinement_level'],0)
        self.assertEqual(r['status'],'pass')

    def test_sensitivity_separate_from_acceptance(self):
        c=rig(.32)
        c['codesign']['travel']['sensitivity']=[dict(id='load',parts=dict(carrier=dict(
             runout_mm=.09,backlash_deg=3,pivot_mm=[0,0,0],axis=[0,0,1])))]
        result,row=run(c)
        self.assertEqual(row['classification'],'bounded')
        self.assertEqual(result['motions'][0]['sensitivity'][0]['newly_exhausted'],1)
        self.assertEqual(result['status'],'pass')

    def test_unbounded_geometry_and_stale_identity(self):
        c=rig()
        c['parts'][0]['file']='not-supplied.step'
        c['parts'][0]['sha256']='1'*64
        ctx=dict(parts=key_by_id(c['parts']),profile=c['machine'],root=Path.cwd())
        ctx['kinematics']=kinematics.analyze(c,ctx)
        result=travel.analyze(c,ctx)
        self.assertEqual(result['status'],'unknown')
        self.assertFalse(result['motions'])

    def test_new_proposal_no_overwrite_and_hash_verification(self):
        c=rig(.35)
        with tempfile.TemporaryDirectory() as temp:
            f=Path(temp)/'case.json';out=Path(temp)/'test'
            save(f,c)
            r=evaluate(f,out,codesign=True)
            self.assertEqual(r['handoff']['recipe_source'],'proposal')
            self.assertEqual(r['codesign']['stages']['travel']['status'],'pass')
            self.assertFalse(r['handoff']['print_authorized'])
            self.assertEqual(read(f),c)
            for ref in r['codesign']['artifacts'].values():
                p=out/ref['file']
                self.assertEqual(sha(p),ref['sha256'])
                data=read(p)
                self.assertEqual(data['case_sha256'],digest(c))
                self.assertEqual(data.pop('result_sha256'),digest(data))
            del c['codesign']['travel']
            save(f,c)
            rr=evaluate(f,Path(temp)/'after',previous=out/'report.json')
            self.assertIn('codesign.omitted',{x['code']for x in rr['findings']})
            del c['codesign']
            save(f,c)
            rr=evaluate(f,Path(temp)/'reset',previous=out/'report.json')
            self.assertEqual(len([x for x in rr['findings'] if x['code']=='codesign.omitted']),4)

if __name__=='__main__':unittest.main()
