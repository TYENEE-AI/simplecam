"""Independent rigs for the contact review and world-coordinate witnesses."""
import sys,unittest,tempfile
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import contacts,kinematics,travel
from simplecam.common import key_by_id,digest

def specimen(gap=.12,samples=4):
    a=dict(id='blade',stock=False,geometry='box',aabb_mm=[[0,0,0],[1,1,1]])
    b=dict(id='guard',stock=True,geometry='box',aabb_mm=[[4+gap,0,0],[5+gap,1,1]])
    m=dict(id='feed',range=[0,3],samples=samples,unit='mm',joints=[
        dict(id='advance',type='prismatic',parts=['blade'],axis=[1,0,0])])
    return dict(machine=dict(tolerances=dict(printed=.1,stock=.05,offset=.05)),parts=[a,b],
             codesign=dict(kinematics=dict(motions=[m]),travel={}),closure=dict(contacts={}))

def setup(c):
    ctx=dict(parts=key_by_id(c['parts']),root=Path.cwd(),profile=c['machine'],coupling={})
    ctx['kinematics']=kinematics.analyze(c,ctx)
    ctx['travel']=travel.analyze(c,ctx)
    return ctx

def review(c):
    ctx=setup(c);before=digest(ctx['travel'])
    result=contacts.analyze(c,ctx)
    assert before==digest(ctx['travel'])
    digest(result)
    return result['pairs'][0]

def rule(gap):
    return dict(id='end_stop',motion='feed',parts=['guard','blade'],kind='stop',
                faces=[dict(point_mm=[4+gap,.5,.5],normal=[-1,0,0]),
                       dict(point_mm=[1,.5,.5],normal=[1,0,0])],min_mm=0,max_mm=1)

class Contact(unittest.TestCase):
    def test_moving_endpoint_is_located(self):
        r=review(specimen())
        self.assertEqual(r['at_q'],3)
        self.assertAlmostEqual(r['witness']['a_mm'][0],4)
        self.assertAlmostEqual(r['witness']['b_mm'][0],4.12)
        self.assertAlmostEqual(r['gap_mm'],.12)
        self.assertAlmostEqual(r['witness']['normal'][0],1)
        self.assertAlmostEqual(r['proposal']['minimum_gain_mm'],.08)
        self.assertEqual(r['proposal']['editable'],['blade'])
        self.assertFalse(r['proposal']['auto_apply'])
        self.assertEqual(r['disposition'],'unknown')

    def test_reverse_order_and_direction_mismatch(self):
        c=specimen()
        r=rule(.12)
        c['closure']['contacts']['rules']=[r]
        a=review(c)
        self.assertEqual(a['mapping'],'explicit_face')
        self.assertEqual(a['disposition'],'blocked')
        self.assertAlmostEqual(a['local_rule']['low_mm'],-.08)
        r['faces'][1]['normal']=[-1,0,0]
        self.assertEqual(review(c)['disposition'],'unknown')
        r['faces'][1]=dict(point_mm=[0,.5,.5],normal=[-1,0,0])
        self.assertEqual(review(c)['disposition'],'unknown')

    def test_matched_chain_preserves_warning(self):
        c=specimen()
        f=dict(id='stack',parts=['blade','guard'],model='chain',kind='avoid',
               features=[dict(part='blade',center=[1,.5,.5],axis='X',inside=-1),
                         dict(part='guard',center=[4.12,.5,.5],axis='X',inside=1)])
        c['fits']=[f]
        result=review(c)
        self.assertEqual(result['matched_fit_ids'],['stack'])
        self.assertEqual(result['disposition'],'warning')
        f['features'][0].update(center=[0,.5,.5],inside=1)
        self.assertEqual(review(c)['mapping'],'owner_only')

    def test_no_override_on_collision_and_refined_pose(self):
        c=specimen(samples=2)
        c['parts'][1]['aabb_mm']=[[1.7,.2,.2],[1.8,.8,.8]]
        c['codesign']['travel']['refine_levels']=4
        result=review(c)
        self.assertEqual(result['at_q'],1.5)
        self.assertEqual(result['disposition'],'blocked')
        self.assertGreater(result['witness']['common_mm3'],0)
        self.assertIsNone(result['witness']['normal'])

    def test_capped_pair_local_rule_checks_actual_distance(self):
        c=specimen(3)
        c['closure']['contacts']['rules']=[rule(3)]
        self.assertEqual(review(c)['disposition'],'blocked')

    def test_stale_frame_rejected(self):
        c=specimen()
        ctx=setup(c)
        ctx['kinematics']['motions'][0]['frames'][-1]['q']+=1
        with self.assertRaises(ValueError):contacts.analyze(c,ctx)

    def test_tight_and_loose_constraints(self):
        c=specimen();ctx=setup(c)
        f=dict(id='diam',kind='slide',model='pair',parts=['blade','guard'],values_mm=[4.4,4],min_mm=.05,max_mm=.9)
        x=dict(classification='budget_exhausted',residual_mm=-.08,members=f['parts'])
        a=contacts.advice(x,f,ctx,{},dict())
        self.assertTrue(a['feasible'])
        self.assertEqual([v['part'] for v in a['alternatives']],['blade'])
        f['max_mm']=.6
        self.assertFalse(contacts.advice(x,f,ctx,{},dict())['feasible'])
        x['before_deflection_mm']=.01
        self.assertEqual(contacts.advice(x,f,ctx,{},dict())['mode'],'verify_loaded_direction')
if __name__=='__main__':unittest.main()
