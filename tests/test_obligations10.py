"""Synthetic fixtures only. No printer, CAD host or external solver needed."""
import unittest,sys,tempfile
from pathlib import Path
from copy import deepcopy
S=Path(__file__).resolve().parents[1]/'skills/simplecam'
sys.path.insert(0,str(S/'scripts'))
from simplecam import dfam,obligations as ob,intent,review
from simplecam.common import read,save,key_by_id,digest

I=[[int(i==j)for i in range(4)] for j in range(4)]

def part(k,b):
    return dict(id=k,stock=False,material='PETG',matrix_mm=I,role='fixture',
                rotation=[r[:3]for r in I[:3]],aabb_mm=b,geometry='box')

def check(case,stage='check',results=None,findings=(),gauges=None):
    ctx=dict(stage=stage,parts=key_by_id(case['parts']),root=Path.cwd(),
             results=results or {},gauging=gauges or {})
    return key_by_id(ob.assess(case,ctx,list(findings))['tasks'])

class Duties(unittest.TestCase):
    def setUp(self):
        self.s=read(S/'assets/concept.json')
        self.load=dict(id='force',target='guide',N=2,direction='+X',limit_mm=.25)
        self.s.update(loads=[self.load])
        self.c=self.bind()

    def bind(self):
        d=dfam.decide(self.s,{'foot':'A','guide':'B'})
        h=dfam.handoff(d)
        parts=[]
        for g in d['selection']['groups']:
            k=d['bindings'][g['members'][0]]
            p=part(k,h['Genovate']['cells_mm'][k]);p.pop('geometry')
            parts.append(dict(p,rotation=g['rotation']))
        return dict(schema='simplecam.case/1',project=self.s['project'],intent=self.s['intent'],
                    machine=self.s['machine'],revision='one',preserve=self.s['preserve'],brief=h['brief'],
                    parts=parts,assembly=dict(moves=h['SolidCraft']['moves'],links=[
                        dict(id='joint',parts=['A','B'],kind='seat',engagement_mm=3,min_engagement_mm=1)]),
                    dfam=d,design=dict(origin='owner'),dfma={})

    def test_bad_requirements(self):
        for delta in [dict(target='absent'),dict(direction='X'),dict(N=True),dict(N=-2),
                      dict(point_mm=[1,2]),dict(limit_mm=0),dict(direction=[0,2,0])]:
            with self.assertRaises(ValueError):dfam.explore(dict(self.s,loads=[dict(self.load,**delta)]))
        with self.assertRaises(ValueError):dfam.explore(dict(self.s,loads=[self.load,self.load]))

    def test_load_in_receipt_and_screen(self):
        order=intent.draft(self.c);r=order['load_requests'][0]
        self.assertEqual((r['part'],r['force_world_n']),('B',[2,0,0]))
        a=intent.preflight(self.c)
        self.assertIn('load/force',key_by_id(a['obligations']['requests']))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);save(p/'input.json',self.c)
            b=review.evaluate(p/'input.json',p/'out','plan')
            self.assertEqual(a['obligations'],b['obligations'])
            self.assertEqual(digest(a['findings']),digest(b['findings']))
            self.assertEqual(read(p/'out/obligations.json'),a['obligations'])
        self.load.update(N=20)
        self.assertNotEqual(r['requirement_sha256'],intent.draft(self.bind())['load_requests'][0]['requirement_sha256'])

    def test_old_receipt_layout(self):
        self.c.pop('dfma')
        self.assertNotIn('load_requests',intent.draft(self.c))
        self.assertEqual(check(self.c)['load/force']['status'],'unknown')

    def test_axes_limit_and_stale_solver(self):
        t=self.c
        marker=ob.load_requests(t)[0]['requirement_sha256']
        model=dict(loads=[dict(total_force_n=[0,-2,0])],criteria=dict(max_displacement_mm=.25))
        spec=dict(id='force',part='B',condition=dict(model=model,requirement_sha256=marker),
                  evidence=dict(scope_sha256='s',result=dict(sha256='r')))
        t['codesign']=dict(coupling=dict(checks=[spec]))
        self.assertEqual(check(t)['load/force']['status'],'blocked')
        key_by_id(t['parts'])['B']['matrix_mm']=[[0,-1,0,0],[1,0,0,0],[0,0,1,0],[0,0,0,1]]
        self.assertEqual(check(t)['load/force']['status'],'unknown')
        res=dict(coupling=dict(checks=dict(force=dict(status='pass',scope_sha256='s',part='B',result_sha256='r',limit_mm=.25))))
        self.assertEqual(check(t,results=res)['load/force']['status'],'pass')
        self.assertEqual(check(t,stage='plan',results=res)['load/force']['status'],'unknown')
        spec['evidence']['scope_sha256']='new'
        self.assertEqual(check(t,results=res)['load/force']['status'],'unknown')
        model['criteria']['max_displacement_mm']=.35
        self.assertEqual(check(t,results=res)['load/force']['status'],'blocked')
        spec['condition']['requirement_sha256']='stale'
        self.assertIn('requirement_changed',check(t)['load/force']['detail'])

    def test_sweep_pair_binding(self):
        c=self.c
        c['dfam']['selection']['pending']=['sweep/guide/foot']
        hit=dict(target='@step.2',status='pass',code='path.sweep',parts=['B'],checked=['B','A'])
        tid='sweep/sweep/guide/foot'
        self.assertEqual(check(c,findings=[hit])[tid]['status'],'pass')
        self.assertEqual(check(c,'plan',findings=[hit])[tid]['status'],'unknown')
        hit['checked']=['B','C']
        self.assertEqual(check(c,findings=[hit])[tid]['status'],'unknown')

    def test_moving_face_and_orientation(self):
        c=self.c;c['assembly']['links'][0]['relative_motion']=True
        pair=dict(classification='budget_exhausted',parts=['B','A::port'],members=['A','B'])
        res=dict(travel=dict(motions=[dict(id='axis',pairs=[pair])]),
                 orientation=dict(parts=dict(A=dict(current_status='pass'))))
        tasks=check(c,results=res)
        self.assertEqual(tasks['orientation/A']['status'],'pass')
        self.assertEqual(tasks['orientation/B']['status'],'unknown')
        self.assertEqual(tasks['contacts/joint']['status'],'unknown')
        witness=dict(motion='other',parts=pair['parts'],disposition='blocked',issue_id='m')
        res['contacts']=dict(pairs=[witness])
        self.assertEqual(check(c,results=res)['contacts/joint']['status'],'unknown')
        witness['motion']='axis'
        self.assertEqual(check(c,results=res)['contacts/joint']['status'],'blocked')

    def test_withdraw_uses_real_path_checker(self):
        c=self.c
        for p in c['parts']:p['geometry']='box'
        path=dict(kind='withdraw',part='B',offsets_mm=[[0,0,0],[0,0,50]])
        c['dfma']['paths']=dict(joint=[path])
        self.assertEqual(check(c)['withdraw/joint']['status'],'pass')
        self.assertEqual(check(c,'plan')['withdraw/joint']['status'],'unknown')
        c['parts'].append(part('stop',[[0,0,32],[33,22,34]]))
        self.assertEqual(check(c)['withdraw/joint']['status'],'blocked')

    def screw(self):
        t=dict(dfma={},parts=[part('shaft',[[0,0,0],[4,4,4]]),part('floor',[[-2,-2,-6],[6,6,0]])],
               assembly=dict(tools=dict(shaft=dict(diameter_mm=4,access_mm=6)),moves=[dict(ids=['floor']),dict(ids=['shaft'])],
                    links=[dict(id='stem',kind='thread',parts=['shaft','floor'],bolt='shaft')]))
        path=dict(kind='driver',step=2,envelope=part('tool',[[0,0,4],[4,4,9]]),offsets_mm=[[0,0,35],[0,0,0]])
        return t,path

    def test_driver_and_seat(self):
        t,p=self.screw()
        tasks=check(t)
        self.assertEqual(tasks['driver/stem']['status'],'unknown')
        self.assertEqual(tasks['connection/stem']['status'],'unknown')
        t['dfma']['paths']=dict(stem=[p])
        self.assertEqual(check(t)['driver/stem']['status'],'pass')
        self.assertEqual(check(t,'plan')['driver/stem']['status'],'unknown')
        box=p['envelope']['aabb_mm']
        p['envelope']['aabb_mm']=[[40,0,4],[44,4,9]]
        self.assertEqual(check(t)['driver/stem']['status'],'unknown')
        p['envelope']['aabb_mm']=box
        t['parts'].append(part('bar',[[0,0,15],[5,5,16]]))
        t['assembly']['moves'][0]['ids'].append('bar')
        self.assertEqual(check(t)['driver/stem']['status'],'blocked')

    def test_binding_tool_drift(self):
        t,p=self.screw()
        t['dfam']=dict(spec=dict(interfaces=[dict(id='stem',driver_mm=8,access_mm=10)]))
        self.assertEqual(check(t)['tool_binding/stem/driver_mm']['status'],'blocked')
        self.assertEqual(check(t)['tool_binding/stem/access_mm']['status'],'blocked')

    def test_measured_feature_match(self):
        c=self.c;c['fits']=[dict(id='slot',parts=['A','B'])]
        g=dict(mode='process_scenario',targets=[dict(fit='slot',part='B')])
        tasks=check(c,gauges=g)
        self.assertEqual(tasks['calibration/slot/A']['status'],'unknown')
        self.assertEqual(tasks['calibration/slot/B']['status'],'warning')
        g['mode']='matched_lot'
        self.assertEqual(check(c,gauges=g)['calibration/slot/B']['status'],'pass')
        g['warnings']=['review']
        self.assertEqual(check(c,gauges=g)['calibration/slot/B']['status'],'warning')

if __name__=='__main__':unittest.main()
