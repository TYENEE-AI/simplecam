"""Process witnesses and negative controls. No slicer or printer required."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,unittest

ROOT=Path(__file__).resolve().parents[1]
SKILL=ROOT/'skills/simplecam'
sys.path.insert(0,str(SKILL/'scripts'))
from simplecam import capability,concept,rules,rulebase,process_design as pd
from simplecam.common import read,save,sha


class Selection(unittest.TestCase):
    def setUp(self):
        self.spec=read(SKILL/'assets/concept.json')
        self.spec['functions'][0]['features'][0]['vertical']=False
        self.req=dict(id='horizontal',scope=dict(process='fdm',model='P2S',material='PETG',feature='seat'),
                      unit='mm',metric='horizontal_bore_mm',limit=5,source='fixture',version='1',
                      action='orient',severity='blocked')
        self.ctx=dict(id='s',function='foot',feature='seat',values=dict(bore_mm=4),failure='hole')
        self.spec['process']=dict(contexts=[self.ctx],requirements=[self.req],
                                  selectors={'horizontal':{'failure':'hole'}})

    def test_before_sorting(self):
        before=deepcopy(self.spec)
        bank=concept.solve(self.spec)
        self.assertEqual(before,self.spec)
        self.assertGreater(bank['reasons']['process'],0)
        self.assertTrue(bank['options'])
        for r in bank['options']:
            self.assertEqual(r['process']['checks'][0]['mismatch'],['axis'])
        self.ctx['values']['bore_mm']=5
        self.assertGreater(len(concept.solve(self.spec)['options']),len(bank['options']))

    def test_unknown_never_promoted(self):
        row=dict(groups=[dict(stock=False,members=['foot'],up='+X')])
        self.assertEqual(pd.concept(self.spec,row)['status'],'blocked')
        self.ctx.pop('failure')
        self.assertEqual(pd.concept(self.spec,row)['status'],'unknown')
        self.req['scope']['material']='PLA'
        self.assertEqual(pd.concept(self.spec,row)['checks'][0]['status'],'not_applicable')
        self.spec['process']['required']=['horizontal']
        self.assertEqual(pd.concept(self.spec,row)['status'],'unknown')
        self.req['source']=''
        with self.assertRaises(ValueError):pd.concept(self.spec,row)

    def test_owner_proposal_and_measured_gate(self):
        self.req.update(metric='floor_mm',limit=.6)
        self.ctx['values']=dict(floor_mm=.5)
        field=dict(id='seat',metric='floor_mm',unit='mm',value=.5,whole_part=True,
                   parameter=dict(name='base',limits_mm=[.45,.9]))
        p=dict(id='foot',stock=False,material='PETG',manufacturing=[field])
        case=dict(machine=self.spec['machine'],parts=[p],dfma=dict(process=self.spec['process']))
        ctx=dict(profile=capability.profile(case['machine'])[0],parts={'foot':p},root=ROOT,stage='plan')
        report=rules.evaluate(case,ctx,'plan',[])
        self.assertEqual(report['proposals'][0]['proposed'],.6)
        self.assertEqual(pd.analyze(case,ctx)['status'],'blocked')
        field['value']=.6
        rules.evaluate(case,ctx,'plan',[])
        self.assertEqual(pd.analyze(case,ctx)['status'],'pass')
        rules.evaluate(case,ctx,'check',[])
        self.assertEqual(pd.analyze(case,ctx)['status'],'unknown')

    def test_cannot_elevate_candidate(self):
        row=dict(groups=[dict(stock=False,members=['foot'],up='+X')])
        record=rulebase.advance('candidate',self.req,'operator','simulation')
        self.spec['process'].update(records=[record],requirements=[])
        with self.assertRaises(ValueError):pd.concept(self.spec,row)


class Access(unittest.TestCase):
    def setUp(self):
        self.sample=dict(straight_radius_mm={s+k:.3 for s in '+-'for k in 'XYZ'},
                         interface_line=101,roof_line=210,bed_mm=[0,0,1])
        self.support=dict(reason='interface',samples=[self.sample])
        self.t=dict(role='driver',origin_mm=[0,0,0],axis=[0,0,1],reach_mm=20,
                    segments=[dict(id='bit',length_mm=3,diameter_mm=1),
                              dict(id='handle',length_mm=9,diameter_mm=8)])

    def test_missing_and_blocked_never_peel(self):
        self.assertEqual(pd.access(self.support,None)['state'],'tool_unknown')
        self.assertEqual(pd.access(self.support,.55)['state'],'straight_exit_blocked')
        r=pd.access(self.support,.4)
        self.assertEqual(r['status'],'unknown')
        self.assertEqual(r['state'],'grip_and_peel_unknown')
        self.assertEqual(pd.access(dict(reason='no_support_paths'),None)['state'],'no_support')

    def test_traceable_observation_required(self):
        r=pd.access(self.support,.4)
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'observation.json'
            save(f,dict(schema='simplecam.peel/1',part='p',step_sha256='a',gcode_sha256='g',
                        preset_sha256='w',actor='fixture',build='1',lot='L',tool='wire',tool_diameter_mm=.4,
                        observation='synthetic control only',removed_intact=True))
            q=dict(peel=dict(p=dict(file=f.name,sha256=sha(f))))
            plate=dict(gcode_sha256='g',preset_sha256='w')
            p=dict(id='p',sha256='a')
            self.assertEqual(pd._peel(r,plate,q,p,dict(root=Path(tmp)))['state'],'peel_observed')
            p['lot']='next'
            self.assertEqual(pd._peel(r,plate,q,p,dict(root=Path(tmp)))['status'],'unknown')

    def test_rotating_handle_and_counterhold(self):
        import build123d as bd
        roles=['driver','counterhold']
        obstacle=bd.Solid.make_box(1,1,2,bd.Plane(origin=(3,-.5,4)))
        a=pd._access([self.t],roles,dict(wall=obstacle),'check',0)
        self.assertEqual(a['status'],'blocked')
        self.assertEqual(a['interferences'][0]['segment'],'handle')
        self.assertIn('missing/counterhold',a['pending'])
        other=dict(self.t,role='counterhold',origin_mm=[-7,0,0])
        b=pd._access([self.t,other],roles,{},'check',0)
        self.assertEqual(b['status'],'blocked')
        self.assertEqual(b['interferences'][0]['other_segment'],'handle')
        other.update(axis=[0,0,-1],origin_mm=[0,0,-1])
        self.assertEqual(pd._access([self.t,other],roles,{},'check',0)['status'],'pass')
        self.assertEqual(pd._access([self.t],roles,{},'check',0)['status'],'unknown')


if __name__=='__main__':unittest.main()
