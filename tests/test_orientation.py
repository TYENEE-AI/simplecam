"""Engine-independent fixtures. No CAD dependency or hardware needed."""
import sys,tempfile,unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import orientation as o
from simplecam.common import sha,save,read

I=[[1,0,0],[0,1,0],[0,0,1]]
X=[[1,0,0],[0,0,-1],[0,1,0]]
Y=[[0,0,1],[0,1,0],[-1,0,0]]


class OrientationTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        self.file=root/'module.stp'
        self.file.write_bytes(b'synthetic source fixture')
        self.key='guide/27'
        self.part=dict(stock=False,id=self.key,rotation=Y,file=self.file.name,sha256=sha(self.file),material='PLA')
        self.profile=dict(process='fdm',model='desk',build_mm=[80]*3,usable_mm=[70,70,80],layer_mm=.2,nozzle_mm=.4)
        self.ctx=dict(parts={self.key:self.part},root=root,out=root,profile=self.profile)
        self.options={}
        self.case=dict(closure=dict(orientation=dict(parts={self.key:self.options})))
        self.fault=None
        self.alt_bed=25
        self.alt_warning=False
        self.oversize=False

    def live(self,req):
        source=Path(req['file'])
        self.assertNotEqual(source,self.file)
        self.assertEqual(sha(source),self.part['sha256'])
        m=dict(process='printing',technology='fdm',partial=False,source=dict(measured_as='brep'))
        raw=dict(status='ok',path=self.key,ok=True,findings=[],measurements=m)
        if req.get('rank_orientations'):
            poses=[dict(orientation=a,rotation=r,rank=i+1,fits=True,
                        support_volume_mm3=5,bed_contact_mm2=20,bbox_mm=[10,20,30])
                   for i,(a,r) in enumerate([(o.CURRENT,I),('tilt',X),('other',Y)])]
            if self.oversize:poses[1]['bbox_mm'][0]=71
            m.update(orientations=dict(candidates=poses))
        else:
            alt=req['rotation']!=self.part['rotation']
            m.update(rules=dict(context=dict(material='pla',nozzle=.4,layer_height=.2)),
                     build_volume=dict(volume_mm=[80]*3,bbox_mm=[10,20,30]),
                     support_volume=dict(estimated_support_volume_mm3=5 if alt else 30,support_contact_mm2=2),
                     bed=dict(contact_area_mm2=self.alt_bed if alt else 20))
            if alt and self.fault:
                raw.update(status='failed',ok=False,findings=[dict(severity='error',code=self.fault)])
            if alt and self.alt_warning:raw['findings'].append(dict(severity='warning',code='new_risk'))
        return dict(engine='dfm test',raw=raw)

    def check(self):
        return o.analyze(self.case,self.ctx)
    def measured(self):
        with patch.object(o.manufacture,'live',self.live):
            self.options['evidence']=o.measure(self.part,self.ctx,self.ctx['root']/'verified.json')
        before=deepcopy((self.case,self.part))
        result=self.check()
        self.assertFalse(result['physical_release'])
        self.assertEqual((self.case,self.part),before)
        return result['parts'][self.key]
    def test_composed_rotation_and_pareto(self):
        v=self.measured()
        self.assertEqual(v['pareto'],['tilt'])
        self.assertEqual(v['proposal']['rotation'],[[0,0,1],[1,0,0],[0,1,0]])
        self.assertFalse(v['proposal']['auto_apply'])
        self.assertEqual(v['unchecked'],['other'])
        self.assertIn('load_direction',v['proposal']['review'])
    def test_no_live_by_default_and_no_stock(self):
        with patch.object(o.manufacture,'live') as runner:
            self.assertEqual(self.check()['status'],'unknown')
            self.case['closure']['orientation']['live']=True
            self.assertEqual(self.check()['status'],'unknown')
            del self.case['closure']['orientation']['live']
            self.ctx['orientation_live']=True
            self.part['stock']=True
            self.assertEqual(self.check()['status'],'unknown')
            runner.assert_not_called()
    def test_wrong_orientation_or_preset_cannot_borrow_evidence(self):
        self.measured()
        self.part['rotation']=I
        self.assertEqual(self.check()['status'],'unknown')
        self.part['rotation']=Y
        self.profile['plate']='other'
        self.assertEqual(self.check()['status'],'unknown')
        del self.profile['plate']
        self.file.write_bytes(b'wrong source')
        self.assertEqual(self.check()['status'],'unknown')
    def test_no_bed_and_failed_candidates_do_not_veto_original(self):
        self.alt_bed=0
        v=self.measured()
        self.assertIsNone(v['proposal'])
        self.assertEqual(v['checks']['tilt']['reasons'],['bed_model_conflict'])
        self.assertEqual(v['status'],'pass')
        self.alt_bed=25
        self.fault='thin'
        v=self.measured()
        self.assertIsNone(v['proposal'])
        self.assertEqual(v['checks']['tilt']['status'],'blocked')
        self.assertEqual(v['status'],'pass')
    def test_load_and_finish_constraints(self):
        self.options.update(faces=dict(seal=dict(axis=[0,1,0],z_range=[-1,.2])),
                            loads=dict(beam=dict(axis=[0,1,0],max_abs_z=.25)))
        v=self.measured()
        self.assertEqual(v['checks']['tilt']['reasons'],['faces.seal','loads.beam'])
        self.assertEqual(v['pareto'],[o.CURRENT])
    def test_hard_limit_bed_area_and_inset(self):
        self.oversize=True
        self.options['min_bed_mm2']=24
        v=self.measured()
        self.assertNotIn('tilt',v['checks'])
        self.assertEqual(v['proposal']['id'],'other')
        self.assertEqual(v['status'],'blocked')
    def test_new_warning_and_bed_tradeoff_stay_for_review(self):
        self.alt_warning=True
        v=self.measured()
        self.assertIsNone(v['proposal'])
        self.alt_warning=False
        self.alt_bed=5
        v=self.measured()
        self.assertIsNone(v['proposal'])
        self.assertEqual(v['pareto'],[o.CURRENT,'tilt'])
    def test_drift_and_relabelled_full_check(self):
        self.measured()
        ref=self.options['evidence']
        src=Path(ref['file'])
        data=read(src)
        data['checks']['tilt']['rotation']=I
        save(src,data)
        self.assertEqual(self.check()['status'],'unknown')
        ref['sha256']=sha(src)
        self.assertEqual(self.check()['status'],'unknown')
    def test_partial_and_missing_coverage(self):
        self.measured()
        ref=self.options['evidence']
        src=Path(ref['file'])
        data=read(src)
        data['checks']['tilt']['raw']['measurements']['partial']=True
        save(src,data)
        ref['sha256']=sha(src)
        self.assertIsNone(self.check()['parts'][self.key]['proposal'])
        self.case['closure']['orientation']['rechecks']=2
        self.assertEqual(self.check()['status'],'unknown')

if __name__=='__main__':unittest.main()
