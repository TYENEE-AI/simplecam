import sys,tempfile,unittest
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import calibration,connections,closure,iteration
from simplecam.common import save,read,digest,sha,item

class Attachment(unittest.TestCase):
    def test_clearance_bore_is_not_missing_stack(self):
        s=dict(stack_mm=[4],female_thread_mm=8,min_engagement_mm=2,
            end='blind',hole_depth_mm=8,min_bottom_mm=.3,available_lengths_mm=[4,6,10,13])
        rows=[connections.thread(dict(s,length_mm=x)) for x in (6,10,13)]
        self.assertEqual([r['bottom_min_mm']for r in rows],[6,2,-1])
        self.assertEqual(rows[-1]['issues'],['bottom'])
        self.assertEqual(rows[-1]['catalogue_mm'],[6,10])

    def test_plain_shank_and_recess(self):
        t=connections.thread(dict(length_mm=[9.8,10.2],stack_mm=[[3.9,4.1],1],
            recess_mm=[.9,1.1],female_thread_mm=5,min_engagement_mm=2,
            unthreaded_mm=7,lead_mm=.2,tip_mm=.1,end='through',max_projection_mm=.5))
        self.assertAlmostEqual(t['grip_mm'][0],3.8)
        self.assertAlmostEqual(t['engagement_min_mm'],2)
        self.assertAlmostEqual(t['feasible_length_mm'][0],9.1)
        self.assertEqual(t['issues'],['projection'])

    def test_snap_recovery_and_validity(self):
        r=dict(beam_mm=20,thickness_mm=2,width_mm=6,modulus_mpa=1000,deflection_mm=1,
               allowable_strain=.006,engagement_mm=.8,min_engagement_mm=.6,set_mm=.3)
        out=connections.snap(r)
        self.assertAlmostEqual(out['strain'],.0075)
        self.assertAlmostEqual(out['tip_reaction_max_N'],1.5)
        self.assertEqual(out['issues'],['strain','overlap'])
        self.assertFalse(connections.snap(dict(r,deflection_mm=4))['within_model'])
        r.update(beam_mm=26,set_mm=.05)
        op=dict(id='joint',kind='snap',parts=['a','b'])
        c=dict(assembly=dict(links=[op]),closure=dict(connections=dict(specs={'joint':r})))
        self.assertEqual(connections.analyze(c,{})['status'],'unknown')

    def test_midpath_access(self):
        def box(x):return dict(aabb_mm=[[x,0,0],[x+1,1,1]],geometry='box')
        ctx=dict(parts=dict(a=box(0),b=box(3)),root=Path('.'))
        case=dict(assembly=dict(moves=[dict(ids=['a']),dict(ids=['b'])]))
        op=dict(parts=['a','b'],bolt='a')
        def probe(s):return connections.access(case,ctx,op,s)['status']
        s=dict(kind='withdraw',part='a',offsets_mm=[[0,0,0],[8,0,0]])
        self.assertEqual(probe(s),'blocked')
        tool=dict(kind='driver',step=1,envelope=box(1),offsets_mm=[[8,0,0],[0,0,0]])
        self.assertEqual(probe(tool),'pass')
        self.assertEqual(probe(dict(tool,step=2)),'blocked')


class Measurements(unittest.TestCase):
    def test_lot_and_repeats(self):
        with tempfile.TemporaryDirectory()as td:
            d=Path(td)
            m=dict(model='printer',device_id='serial',nozzle_mm=.4,layer_mm=.2,plate='a',preset_sha256='1'*64)
            p=dict(material='PETG',lot='roll',rotation=[[1,0,0],[0,1,0],[0,0,1]],stock=False)
            op=dict(feature='bore',axis='X',nominal_mm=6,part='nut',metric='diameter')
            signature=digest(calibration.scope(m,p,op))
            z=[dict(id=str(i),specimen=str(i),scope_sha256=signature,measured_mm=v,
                    instrument_uncertainty_mm=.02)for i,v in enumerate((6.1,5.8,6.02))]
            def run():
                save(d/'s.json',dict(schema='simplecam.observations/1',readings=z))
                cfg=dict(source=dict(file='s.json',sha256=sha(d/'s.json')),targets=[op],apply_conservative=True)
                return calibration.analyze(dict(machine=m,closure=dict(calibration=cfg)),dict(parts=dict(nut=p),root=d))
            out=run()
            self.assertAlmostEqual(out['overrides']['nut']['surface_mm'],.22)
            t=dict(parts=dict(nut=dict(surface_mm=.25)))
            calibration.apply(t,dict(tolerances={'printed':.1}),out)
            self.assertEqual(t['parts']['nut']['surface_mm'],.25)
            p['lot']='other'
            self.assertFalse(run()['overrides'])
            p['lot']='roll'
            z[0]['specimen']='1'
            self.assertEqual(run()['status'],'unknown')

class Branch(unittest.TestCase):
    def setUp(self):
        self.r=dict(id='height',value_mm=6.,parts=['insert'],increment_mm=.05,range_mm=[5.8,6.1],
            responses=[dict(motion='m',pair=['insert','guide'],gain=-1,minimum_mm=.02)])
        self.c=dict(closure=dict(repair=dict(parameters=[self.r])))
        self.p=dict(parts=['insert','guide'],residual_mm=-.06,classification='budget_exhausted')
        self.state=dict(parts=dict(insert=dict(stock=False,sha256='a')),travel=dict(
           motions=[dict(id='m',range=[0,1],pairs=[self.p])]))
    def job(self):return closure.propose(self.c,self.state)[0]

    def test_bounded_discrete_response(self):
        self.assertEqual(self.job()['next_mm'],5.9)
        self.r['range_mm']=[5.95,6.1]
        self.assertEqual(self.job()['status'],'no_feasible_step')
        self.p['classification']='mesh_only'
        self.assertEqual(self.job()['status'],'unknown')
        self.state['parts']['insert']['stock']=True
        with self.assertRaises(ValueError):self.job()

    def test_identity_not_totals(self):
        a=item('fit','feature','warning','thin','d','a')
        b=dict(a,target='shaft',status='blocked')
        hist=closure.history([a,a],[b])
        self.assertTrue(any(x['change']=='worse' for x in hist))
        self.assertEqual(closure.history([a,b],[b,a]),[])

    def test_remeasure_and_require_interval(self):
        old=self.state['travel'];new=deepcopy(old)
        r=new['motions'][0]['pairs'][0]
        r.update(classification='bounded',residual_mm=.04,interval_lower_mm=-.1,unresolved_segments=0)
        info=dict(findings=[],profile_sha256='a',codesign=dict(stages={}))
        with self.assertRaises(ValueError):iteration.validate(info,info,old,new,self.job(),{})
        r['interval_lower_mm']=.01
        iteration.validate(info,info,old,new,self.job(),{})
        with self.assertRaises(ValueError):iteration.validate(info,dict(info,profile_sha256='b'),old,new,self.job(),{})

    def test_lost_plate_and_stale_file(self):
        a=dict(id='one',input=dict(sha256='old'),parts=[dict(id='insert')])
        with self.assertRaises(KeyError):iteration.replace_plates(dict(plates=[a]),{},set(['insert']),{})
        with self.assertRaises(ValueError):
            iteration.replace_plates(dict(plates=[a]),dict(one=dict(stls=dict(insert={}),input=a['input'])),set(['insert']),{})

    def test_failed_owner_keeps_sealed_input(self):
        with tempfile.TemporaryDirectory()as td:
            d=Path(td)
            self.c['parts']=[dict(id='insert',stock=False,sha256='a')]
            save(d/'case.json',self.c)
            code=digest(self.c)
            t=dict(self.state['travel'],case_sha256=code)
            save(d/'travel.json',dict(t,result_sha256=digest(t)))
            rep=dict(case_sha256=code,closure=dict(requests=[self.job()]),findings=[],
                codesign=dict(stages=dict(travel={}),artifacts=dict(travel=dict(sha256=sha(d/'travel.json')))))
            save(d/'report.json',dict(rep,report_sha256=digest(rep)))
            def fail(c,j,w):
                c['parts'].clear()
                raise RuntimeError('unavailable')
            log=iteration.cycle(d/'case.json',d,d/'copy',fail)
            self.assertEqual(log['status'],'rolled_back')
            self.assertEqual(digest(read(d/'case.json')),log['active_sha256'])
            save(d/'travel.json',{})
            with self.assertRaises(ValueError):iteration.cycle(d/'case.json',d,d/'copy2',fail)
