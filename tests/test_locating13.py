"""Rigid-motion and end-stop counterexamples. These dimensions are test fixtures."""
from pathlib import Path
import sys, unittest, tempfile
from copy import deepcopy
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'skills/simplecam/scripts'))
from simplecam.common import read,key_by_id,sha,digest
from simplecam import locating,loop,intent,comparison,feedback

def fixture():
    c=read(root/'examples/fixture/concept.json')
    c['parts'][0]['sha256']='a'*64
    c['fits'][0]['values_mm'][0]=5.36
    guides=[dict(id='j'+str(i)+str(j),point_mm=[0,0,i],normal=n)
            for i in [-1,1] for j,n in enumerate(([1,0,0],[0,1,0]))]
    def end(sign):
        return dict(part='pin',moving_mm=[0,0,sign],fixed_mm=[0,0,2*sign],
            loss_mm=.10,gain_mm=.15,min_mm=.80,max_mm=1.2)
    # Design datum at z=-1. On the negative stroke, a positive relief moves
    # the witness up, leaving the stop datum itself unchanged.
    stop=end(-1)
    stop['guards']=[dict(id='wall',part='pin',moving_mm=[1.5,0,-1],fixed_mm=[1.5,0,-2.1],
                   min_mm=.12,budget_mm=.14,parameter='face')]
    g=dict(id='bearing',part='sleeve',reference='pin',origin_mm=[0,0,0],guides=guides,
           free=[dict(kind='rotate',axis=[0,0,1])],
           travel=dict(axis=[0,0,1],negative=stop,positive=end(1)))
    p=dict(name='face',part='sleeve',value_mm=0.,limits_mm=[0,.7],increment_mm=.05,
        owner='SolidCraft',auto=True,complete=True)
    c['dfma']=dict(locating=dict(groups=[g],parameters=[p]))
    return c,g,p

class Locate(unittest.TestCase):
    def setUp(self):
        self.c,self.g,self.p=fixture()
        self.end=self.g['travel']['negative']
        self.guard=self.end['guards'][0]
    def plan(self):
        return loop.plan(self.c)
    def test_bilateral(self):
        r=locating.mobility(self.g)
        self.assertEqual((r['status'],r['free_dof'],r['rank']),('pass',2,4))
    def test_wrong_axis_same_rank(self):
        self.g['free'][0]['axis']=[1,0,0]
        r=locating.mobility(self.g)
        self.assertEqual((r['free_dof'],r['expected'],r['lost_dof'],r['extra_dof']),(2,2,1,1))
        self.assertEqual(self.plan()['action'],'revise_interface')
    def test_under_guided(self):
        self.g['guides'].pop()
        self.assertEqual(locating.mobility(self.g)['extra_dof'],1)
        self.assertIsNone(self.plan()['candidate'])
    def test_over_guided(self):
        self.g['guides'].append(dict(id='lock',point_mm=[1,0,1],normal=[0,1,0]))
        self.assertEqual(locating.mobility(self.g)['lost_dof'],1)
        self.assertIsNone(self.plan()['candidate'])
    def test_redundant_not_proven_jam(self):
        self.p['value_mm']=.25
        self.g['guides'].append(dict(self.g['guides'][0],id='duplicate'))
        r=locating.mobility(self.g)
        self.assertEqual((r['status'],r['dependent']),('unknown',['duplicate']))
        self.assertEqual(self.plan()['action'],'verify_location')
    def test_missing_end(self):
        self.g['travel'].pop('positive')
        self.assertIsNone(self.plan()['candidate'])
    def test_oblique_frame(self):
        from numpy import array
        R=array([[.6,0,.8],[0,1,0],[-.8,0,.6]])
        for guide in self.g['guides']:
            for k in ('normal','point_mm'):guide[k]=(R@guide[k]).tolist()
        for m in [self.g['travel'],*self.g['free']]:m['axis']=(R@m['axis']).tolist()
        self.assertEqual(locating.mobility(self.g)['status'],'pass')
    def test_bad_stop(self):
        self.end['fixed_mm'][1]=1.
        self.assertEqual(self.plan()['action'],'verify_location')
    def test_maximum_play(self):
        self.g['travel']['positive']['gain_mm']=.21
        self.assertEqual(self.plan()['action'],'revise_interface')
    def test_tight_end(self):
        self.end['loss_mm']=.25
        self.assertIsNone(self.plan()['candidate'])
    def test_grid(self):
        src=digest(self.c)
        q=self.plan()
        self.assertEqual((q['action'],q['location_edits'][0]['new_mm']),('rebuild',.2))
        self.assertEqual(digest(self.c),src)
        self.assertFalse(q['physical_release'])
        self.assertEqual(loop.plan(q['candidate'])['action'],'build')
    def test_multi_use(self):
        self.end['guards'].append(dict(self.guard,id='second',min_mm=.36))
        self.assertEqual(self.plan()['location_edits'][0]['new_mm'],.4)
    def test_min_feature(self):
        self.p['min_nonzero_mm']=.35
        self.assertEqual(self.plan()['location_edits'][0]['new_mm'],.35)
    def test_no_grid_solution(self):
        self.p['limits_mm']=[0,.18]
        self.assertEqual(self.plan()['action'],'revise_interface')
    def test_no_owner_consent(self):
        for k in ('complete','auto'):
            self.p[k]=False
            self.assertEqual(self.plan()['action'],'approval_required')
            self.p[k]=True
    def test_conflicting_uses(self):
        self.p['name']='bore'
        with self.assertRaisesRegex(ValueError,'locked or shared'):self.plan()
    def test_locked_stock(self):
        self.p['part']='pin'
        with self.assertRaisesRegex(ValueError,'locked or shared'):self.plan()
    def test_mixed_jobs(self):
        self.c['fits'][0]['values_mm'][0]=4.8
        self.assertEqual(self.plan()['action'],'resolve_dependencies')
    def test_claim_cannot_close(self):
        old=self.plan()['preflight']['locating']['findings'][0]
        self.p['value_mm']=.25
        current=self.plan()['preflight']['locating']['findings']
        self.assertFalse(feedback.proven(old,current))
    def test_cad_remeasurement_and_stale_waiver(self):
        import build123d as b
        with tempfile.TemporaryDirectory()as d:
            d=Path(d)
            def box(x,z,w,h):
                return b.Box(w,3,h).moved(b.Location((x,0,z)))
            # A frame with two low shoulders and a planar housing behind them.
            pin=box(0,2.5,6,1)+box(0,-2.55,6,.9)+box(0,-2.15,1,.3)
            sleeve=box(0,.125,4,1.75)+box(0,-.8,.9,.4)
            for p,shape in zip(self.c['parts'],[pin,sleeve]):
                f=d/(p['id']+'.step');b.export_step(shape,f)
                p.update(sha256=sha(f),file=str(f),matrix_mm=[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]])
            ctx=dict(stage='check',parts=key_by_id(self.c['parts']),root=d)
            self.p['value_mm']=.25
            chk=locating.analyze(self.c,ctx)
            self.assertEqual(chk['status'],'pass',chk)
            self.p['value_mm']=.3
            self.assertEqual(locating.analyze(self.c,ctx)['status'],'unknown')
            self.p['value_mm']=.25
            self.c['parts'][1]['sha256']='0'*64
            self.assertEqual(locating.analyze(self.c,ctx)['status'],'unknown')
    def test_job_drops_revision_evidence(self):
        self.c['parts'][1]['dfm']={'file':'stale'}
        self.c['artifacts']=[]
        q=self.plan()['candidate']
        self.assertNotIn('dfm',q['parts'][1])
        self.assertNotIn('artifacts',q)
        self.assertEqual(q['design']['pending_rebuild'],['sleeve'])
    def test_unmeasured_revision_and_real_scope(self):
        from simplecam import proof13
        def task(c):
            return next(t for t in loop.plan(c)['preflight']['obligations']['tasks'] if t['kind']=='calibration')
        old=task(self.c)
        self.c['fits'][0]['source_hashes']={'sleeve':'a'*64}
        new=task(self.c)
        self.assertEqual(old['status'],'unknown')
        self.assertFalse(proof13.task_changed(old,new))
        self.assertTrue(proof13.task_changed(dict(old,status='pass'),new))
        self.c['parts'][1]['rotation']=[[0,1,0],[-1,0,0],[0,0,1]]
        self.assertTrue(proof13.task_changed(new,task(self.c)))
        self.c['fits'][0]['min_mm']=.072
        self.assertTrue(proof13.task_changed(new,task(self.c)))
    def test_reprobe_prior_neighbour(self):
        from unittest.mock import patch
        c=deepcopy(self.c)
        c['fits'].extend([dict(self.c['fits'][0],id='untouched',parts=['a','b']),
                          dict(self.c['fits'][0],id='other',parts=['c','d'])])
        ctx=dict(root=root,previous=dict(findings=[dict(target='untouched',code='fit.section')]))
        measured=[]
        def witness(doc,ctx):
            measured.extend(f['id']for f in doc['fits'])
            raise RuntimeError('probe called')
        with patch('simplecam.intent.verify',return_value=({},dict(native={'sleeve':1}))), \
             patch('simplecam.channels.audit',return_value=([],[])),patch('simplecam.sections.probe',side_effect=witness):
            with self.assertRaisesRegex(RuntimeError,'probe called'):intent.analyze(c,ctx)
        self.assertEqual(set(measured),{'seat','untouched'})
    def test_regression_same_severity(self):
        def observed(m):
            end=dict(side='positive',guards=[dict(id='one',margin_mm=m)])
            row=dict(id='g',ends=[end],basis='step_at_stated_datum',criteria_sha256='same')
            return dict(findings=[],locating=dict(checks=[row]))
        self.assertEqual(comparison.compare(observed(.3),observed(.1))['counts'],{'margin_loss':1})

if __name__=='__main__':unittest.main()
