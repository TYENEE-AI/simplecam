"""Offline checks of bounded STEP and deposition probes on generated primitives."""
from pathlib import Path
import tempfile
import sys
import unittest
import numpy as np
import build123d as bd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam import localcheck,codesign
from simplecam.common import digest,sha,read
from simplecam.beads import connectivity
from simplecam.deposition import region_paths


def paths(*rows):
    return np.asarray([[x,y,u,v,.4,k,line]for line,(x,y,u,v,k) in enumerate(rows,100)],float)


class LocalEvidence(unittest.TestCase):
    def setUp(self):
        root=tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path=Path(root.name)
        self.part=dict(id='body',stock=False,file='body.step',rotation=np.eye(3).tolist(),
                       matrix_mm=np.eye(4).tolist())
        self.ctx=dict(parts={'body':self.part},root=self.path,out=self.path,
            profile=dict(process='fdm',layer_mm=.2,wall_screen_mm=.8,floor_screen_mm=.4))
        self.case=dict(closure=dict(localcheck=dict(parts=['body'],grid=16,feature_scan=True)))

    def export(self,solid):
        path=self.path/self.part['file']
        bd.export_step(solid,path)
        self.part['sha256']=sha(path)

    def test_true_normal_changes_chord_screen(self):
        self.export(bd.Rot(0,0,25)*bd.Box(.74,10,4))
        data=localcheck.analyze(self.case,self.ctx)
        x=data['parts'][0]['X']
        self.assertGreater(x['minimum_mm'],.8)
        self.assertEqual(x['normal_check']['status'],'unknown')
        self.assertAlmostEqual(x['refinement']['sample']['thickness_mm'],.74)
        self.assertTrue(x['refinement']['centre_matched'])
        self.assertEqual('warning',next(f for f in data['findings']if f['code']=='dfm.local.thickness')['status'])
        self.assertEqual(data['summary']['normal_refined'],1)
        digest(data)

    def test_chord_across_one_curved_face_is_not_verified_wall(self):
        self.export(bd.Cylinder(3,4))
        d=localcheck.analyze(self.case,self.ctx)
        self.assertEqual(d['parts'][0]['X']['refinement']['reason'],'same_face')
        self.assertGreater(d['summary']['normal_unresolved'],0)
        self.assertEqual('unknown',next(q['status']for q in d['findings']if q['code']=='dfm.local.thickness'))

    def test_nonround_pair_from_assembly_to_print_frame(self):
        self.export(bd.Box(12,12,5)-bd.Box(4,6,7))
        self.part['matrix_mm']=[[0,-1,0,11],[1,0,0,40],[0,0,1,2],[0,0,0,1]]
        self.part['rotation']=[[0,0,1],[0,1,0],[-1,0,0]]
        self.case['fits']=[dict(id=span,parts=['body','shaft'],model='pair',requires_profile=True,
            features=[dict(part='body',center=[11,40,2],span=span,axis='Z',hole=True,mm=w)])
            for span,w in [('X',6),('Y',4)]]
        codesign.run(self.case,self.ctx,None)
        report=read(self.path/'localcheck.json')
        region=report['parts'][0]['regions'][0]
        self.assertEqual(region['fit_ids'],['X','Y'])
        self.assertEqual(len(region['faces']),4)
        self.assertEqual(region['requested'],16)
        self.assertEqual(region['unresolved'],0)
        self.assertFalse(region['unmatched'])
        self.assertEqual(region['status'],'unknown')
        self.assertEqual(region['print_axis'],[1,0,0])
        self.assertTrue(any(r['code']=='dfm.local.region' for r in report['findings']))
        self.case['fits'][0]['features'][0]['mm']=5.8
        q=localcheck.analyze(self.case,self.ctx)['parts'][0]['regions'][0]
        self.assertEqual(q['unmatched'],['X'])

    def test_fit_support_requires_tool_and_removal_evidence(self):
        verts,faces=(bd.Box(12,12,5)-bd.Box(4,6,7)).tessellate(.01)
        tri=np.array([tuple(p)for p in verts])[np.asarray(faces)]
        surfaces=(tri,tri.min(1),tri.max(1))
        cfg=dict(regions=[dict(fit_ids=['slot'],hole=True,print_mm=[0,0,.3],faces=[3],
                               samples=[dict(point_mm=[2,0,.3])])])
        sliced={.4:paths((2,-4,2,4,0))}
        support={.4:paths((0,-2,0,2,4))}
        def check(d):
            return region_paths(cfg,np.asarray,surfaces,sliced,support,.2,d)[0]
        self.assertEqual(check(1)['reason'],'support_at_fit')
        self.assertIn('+Z',check(1)['tool_rays'])
        self.assertEqual(check(1)['status'],'unknown')
        self.assertEqual(check(5)['status'],'warning')
        self.assertEqual(check(5)['tool_rays'],[])


class LayerContact(unittest.TestCase):
    def setUp(self):
        self.bed=paths((0,0,1,0,0),(9,0,10,0,0))
    def test_two_islands_join_by_bridge(self):
        d=connectivity({.2:self.bed,.4:paths((0,0,10,0,3))},{},.2,None)
        self.assertEqual(d['first_islands'],2)
        self.assertEqual(d['status'],'pass')
        self.assertEqual(d['unsupported_candidates'],0)
        digest(d)
    def test_isolated_start_locates_line(self):
        d=connectivity({.2:self.bed,.4:paths((1,0,1,2,1),(20,0,21,0,1))},{},.2,0)
        self.assertEqual(d['status'],'unknown')
        self.assertEqual(d['unsupported_candidates'],1)
        self.assertEqual(d['events'][0]['first_line'],101)
    def test_bridge_and_support_require_distinct_evidence(self):
        model={.2:self.bed,.4:self.bed,.6:paths((3,0,6,0,3))}
        unsupported=connectivity(model,{},.2,.2)
        self.assertEqual(unsupported['bridge_review'],1)
        self.assertEqual(unsupported['unsupported_candidates'],0)
        supported=connectivity(model,{.2:paths((4,0,5,0,4))},.2,.2)
        self.assertEqual(supported['support_backed'],1)
        self.assertEqual(supported['status'],'pass')
        model[.6]=paths((3,0,6,0,0))
        unknown=connectivity(model,{.2:self.bed},.2,None)
        self.assertEqual(unknown['unknown_support'],1)
        self.assertEqual(unknown['status'],'unknown')
    def test_stopped_budget_and_missing_layer(self):
        d=connectivity({.2:paths((0,0,80000,0,1))},{},.2,.2)
        self.assertEqual(d['checked'],0)
        self.assertEqual(d['status'],'unknown')
        d=connectivity({.2:self.bed,.6:self.bed},{},.2,.2)
        self.assertEqual(d['missing_predecessors'],1)
        self.assertEqual(d['status'],'unknown')

if __name__=='__main__':unittest.main()
