"""Synthetic witnesses, with a real STEP tool sweep. No project files."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import comparison,feedback,obligations,process_design,proof13
from simplecam.common import digest,save,sha,item


def signed_task(status='unknown'):
    ch=digest('unit')
    tid='driver/x'
    task=dict(kind='driver',id=tid,question='insert',owner='CAD',target='x',parts=['a','b'],
              scope_sha256=digest([ch,tid,'check']),criteria_sha256=digest('same'),
              evidence=[dict(status=status)],status=status)
    return dict(case_sha256=ch,stage='check',obligations=dict(case_sha256=ch,stage='check',tasks=[task]),
                findings=[] if status=='pass' else [
                    item('insert','x',status,'dfma.driver','','',parts=['a','b'],issue_id=tid,obligation=tid)])


class Compare(unittest.TestCase):
    def setUp(self):
        self.a=signed_task()
        self.b=signed_task('pass')

    def counts(self):
        return comparison.compare(self.a,self.b)['counts']

    def test_legacy_positive_and_warning(self):
        del self.a['obligations']['tasks'][0]['criteria_sha256']
        self.assertEqual(self.counts(),{'improved':1})
        self.assertEqual(comparison.compare(self.b,self.a)['counts'],{'changed_basis':1})
        self.assertEqual(comparison.compare(self.b,signed_task())['counts'],{'worse':1})

    def test_scope_owner_stage_missing_criterion(self):
        for change,want in [
            ({'scope_sha256':'original'},'lost_evidence'),({'evidence':[]},'lost_evidence'),
            ({'owner':'new'},'changed_basis'),({'criteria_sha256':'new'},'changed_basis'),
            ({'parts':['a','c']},'lost_evidence')]:
            self.b=signed_task('pass')
            self.b['obligations']['tasks'][0].update(change)
            self.assertIn(want,self.counts())
        self.b=signed_task('pass');self.b['stage']='plan'
        self.assertEqual(self.counts(),{'lost_evidence':1})

    def test_disappeared_positive_and_negative(self):
        self.a=self.b
        self.b=dict(findings=[])
        self.assertEqual(self.counts(),{'lost_evidence':1})
        self.a=signed_task()
        self.assertEqual(self.counts(),{'lost_evidence':1})

    def test_active_policy_changes_are_not_erased_by_another_round(self):
        with TemporaryDirectory()as home:
            p=Path(home)/'previous.json'
            case=dict(project='fixture',intent='retain',parts=[])
            def doc(version,status):
                return dict(schema='simplecam.report/1',project='fixture',intent='retain',parts={},
                    profile_sha256=digest({}),rules={'active_sha256':version},
                    findings=[item('retain','tab',status,'retention','','',parts=[])])
            def next_report(previous,version):
                save(p,dict(previous,report_sha256=digest(previous)))
                current=doc(version,'pass')
                current['changes']=feedback.compare(p,case,{},{},current['findings'],current['rules'])
                return current
            base=doc('high','blocked')
            changed=next_report(base,'low')
            self.assertEqual(len(changed['changes']['outstanding']),1)
            same=next_report(changed,'low')
            self.assertEqual(len(same['changes']['outstanding']),1)
            self.assertEqual(same['changes']['outstanding'][0]['origin_basis']['rules'],'high')
            self.assertFalse(next_report(base,'high')['changes']['outstanding'])


class Tool(unittest.TestCase):
    def setUp(self):
        import build123d as bd
        self.home=TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.root=Path(self.home.name)
        self.parts={}
        self.moves=[]
        self.body('pin',bd.Solid.make_cylinder(4,9))
        self.path=dict(kind='driver',step=1,diameter_mm=4,
            envelope=dict(geometry='box',aabb_mm=[[-2,-2,9],[2,2,17]]),
            offsets_mm=[[0,0,50],[0,0,0]])
        self.tip=dict(role='driver',axis=[0,0,1],origin_mm=[0,0,9],reach_mm=50,
                      segments=[dict(id='tip',diameter_mm=4,length_mm=8),
                                dict(id='handle',diameter_mm=12,length_mm=14)])
        self.hold=dict(deepcopy(self.tip),role='counterhold',axis=[0,0,-1],origin_mm=[0,0,-.3])
        self.work=dict(id='fix',after='pin',tools=[self.tip,self.hold])
        link=dict(id='join',kind='thread',parts=['pin'],bolt='pin')
        self.case=dict(assembly=dict(moves=self.moves,links=[link],tools={'pin':dict(diameter_mm=4)}),
                       dfma=dict(paths=dict(join=[self.path]),process=dict(tools=[self.work])))
        self.ctx=dict(root=self.root,stage='check',parts=self.parts,profile={'process':'fdm'})
        self.cache={}

    def body(self,k,s):
        import build123d as bd
        path=self.root/(k+'.step')
        bd.export_step(s,path)
        self.parts[k]=dict(stock=True,id=k,file=path.name,sha256=sha(path),
                      matrix_mm=[[int(i==j)for i in range(4)]for j in range(4)])
        self.moves.insert(0,dict(method='thread',ids=[k],waypoints_mm={k:[[0,0,60],[0,0,0]]}))

    def station(self):
        return process_design.station(self.case,self.ctx,self.work,self.cache)

    def test_contact_and_work_reach(self):
        for z,expected in [(9,'blocked'),(9.25,'pass')]:
            self.tip['origin_mm'][2]=z
            q=self.station()
            self.assertEqual(q['status'],'pass')
            h=q['terminal']
            self.assertEqual(h['original_status'],expected)
            self.assertEqual(h['work']['interferences'][0]['intersection_mm3'],0)
            self.assertEqual(h['approach']['status'],'pass')
            self.assertEqual(h['target'],'pin')
            self.assertEqual(h['checked'],['pin'])
            self.assertEqual(q['tools_sha256'],digest(self.work['tools']))

    def test_missing_path_and_positive_clearance(self):
        self.work['clearance_mm']=.2
        self.assertEqual(self.station()['status'],'blocked')
        self.work.pop('clearance_mm')
        self.path['envelope']['aabb_mm'][0][2]=9.5
        self.assertEqual(self.station()['status'],'blocked')
        self.case['dfma']['paths']={}
        self.assertEqual(self.station()['status'],'blocked')

    def test_missing_counterhold_and_shifted_tip(self):
        self.work['tools']=[self.tip]
        self.assertEqual(self.station()['status'],'blocked')
        self.work['tools'].append(self.hold)
        self.tip['origin_mm'][0]=.1
        self.assertEqual(self.station()['status'],'blocked')
        self.tip['origin_mm']=[0,0,8.99]
        self.assertEqual(self.station()['status'],'blocked')

    def test_handle_obstacle_during_stroke(self):
        import build123d as bd
        # Clear at both endpoints. A collision during the stroke may not be ignored.
        self.body('wall',bd.Solid.make_box(1,2,2,bd.Plane(origin=(4,-1,39))))
        self.path['step']=2
        q=self.station()
        self.assertEqual(q['status'],'blocked')
        self.assertTrue(any(f['obstacle']=='wall' and f['segment']=='handle'for f in q['interferences']))

    def test_station_policy_and_scope(self):
        def report():
            work=self.station()
            a=deepcopy(self.case['dfma'])
            h=digest(self.case)
            ob=obligations.assess(self.case,self.ctx,[])
            return dict(stage='check',case_sha256=h,obligations=ob,
                rules=dict(selection=a,active_sha256=digest(a)),
                process=dict(stage='check',case_sha256=h,checks=[work]))
        old=report()
        self.tip['origin_mm'][2]=9.25
        new=report()
        self.assertTrue(proof13.same_policy(old,new))
        self.assertTrue(proof13.recheck_tool(old,new,'fix'))
        new['obligations']['tasks']=[]
        self.assertFalse(proof13.recheck_tool(old,new,'fix'))
        self.tip['segments'][-1]['length_mm']+=1
        self.assertFalse(proof13.same_policy(old,report()))


if __name__=='__main__':
    unittest.main()
