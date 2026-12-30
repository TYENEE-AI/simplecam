"""Independent mechanisms, dimensions and names. No project fixtures required."""
import importlib.util
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/simplecam/scripts'))
from simplecam.common import sha,save
from simplecam.joint_features import I,point
from simplecam.kinematics import analyze,displacement


class JointModels(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.parts={k:dict(id=k,matrix_mm=I,stock=False)for k in "ABCDEFG"}
        self.ctx=dict(parts=self.parts,root=self.root)

    def run_model(self,joints,span=(0,90),n=4,fits=None,geometry=False,**cfg):
        motion=dict(id="measure",range=list(span),samples=n,joints=joints)
        c={"fits":fits or [],"codesign":{"kinematics":dict(motions=[motion],geometry=geometry,**cfg)}}
        result=analyze(c,self.ctx)
        json.dumps(result,allow_nan=False)
        return result

    def motor(self):
        body=self.root/"arbitrary.step"
        body.write_bytes(b"source binding test only")
        self.parts["B"].update(stock=True,sku="motor",file=body.name,sha256=sha(body),
                               matrix_mm=[[0,-1,0,4],[1,0,0,7],[0,0,1,3],[0,0,0,1]])
        meta=dict(id="motor",units="mm",sha256=dict(step=sha(body)),interfaces=[
            dict(id="east",type="rotary_output",point_mm=[5,0,0],axis=[1,0,0],
                 projection_mm=3,diameter_mm=4),
            dict(id="west",joint="revolute",point_mm=[-5,0,0],axis=[-1,0,0],projection_mm=3,diameter_mm=4)])
        save(self.root/"interface.json",meta)

    def test_fit_selects_only_one_end_in_a_rotated_instance(self):
        self.motor()
        fits=[dict(id="bracket",parts=["A","B"],kind="locate",model="pair",features=[
            dict(part="A",hole=True,center=[4,11,3],axis="Y",span="Z"),
            dict(part="B",hole=False,center=[4,11,3],axis="Y",span="Z")])]
        joints=[dict(id="node",type="auto",parts=["A"])]
        out=self.run_model(joints,fits=fits)
        self.assertEqual(out["status"],"pass")
        self.assertEqual(out["joints"][0]["ports"],["B::east"])
        p=out["ports"][0]
        self.assertEqual(p["origin_mm"],[4,12,3])
        self.assertEqual(p["axis"],[0,1,0])
        m=out["motions"][0]
        self.assertEqual(m["parts"],["A"])
        end=m["frames"][-1]
        self.assertEqual(end["port_transforms"]["B::east"],end["transforms"]["A"])
        self.assertLess(math.dist(point(end["transforms"]["A"],[5,11,3]),[4,11,2]),1e-8)
        self.assertIn("B::east",m["segment_bounds"][0])
        self.assertNotIn("B",end["transforms"])

    def test_opposed_ports_and_contradictory_datum(self):
        self.motor()
        j=dict(id="r",type="revolute",parts=["A","F"],ports=["B::east","B::west"])
        out=self.run_model([j])
        self.assertEqual(len(out["motions"][0]["frames"][-1]["port_transforms"]),2)
        j.update(origin_mm=[4,10,3.5])
        self.assertEqual(self.run_model([j])["status"],"blocked")
        (self.root/"arbitrary.step").write_bytes(b"changed")
        out=self.run_model([j])
        self.assertEqual(out["status"],"unknown")
        self.assertEqual(out["ports"],[])
        self.assertEqual(out["motions"],[])

    def test_pin_coupled_transmission_and_limits(self):
        joints=[
            dict(id="c",type="lever",parts=["C"],driver="b",radius_mm=5,offset_mm=-1,
                 axis="Z",origin_mm=[10,5,0]),
            dict(id="b",type="prismatic",parts=["B"],driver="a",pin_mm=[3,0,0],axis="Y"),
            dict(id="a",type="revolute",parts=["A"],axis="Z",origin_mm=[0,0,0]),
            dict(id="d",type="slot_rocker",parts=["D"],driver="a",pin_mm=[3,0,0],
                 axis="Z",origin_mm=[-9,0,0]),
            dict(id="e",type="orbit",parts=["E"],driver="a",pin_mm=[3,0,0])]
        m=self.run_model(joints,n=10)["motions"][0]
        end=m["frames"][-1]
        self.assertAlmostEqual(end["values"]["b"],3)
        self.assertAlmostEqual(end["values"]["c"],math.degrees(math.asin(.4)+math.asin(.2)))
        self.assertAlmostEqual(end["values"]["d"],math.degrees(math.atan(1/3)))
        self.assertLess(math.dist(point(end["transforms"]["E"],[7,2,6]),[4,5,6]),1e-8)
        joints[0]["radius_mm"]=1.5
        self.assertEqual(self.run_model(joints)["status"],"blocked")

    def test_nonmonotone_nested_slider_total_variation(self):
        # The nested part returns to its initial location but sweeps several circles.
        joints=[dict(id="ecc",parts=["A"],type="revolute",origin_mm=[0,0,0],axis="Z"),
                dict(id="guide",parts=["B"],type="prismatic",axis="Y",driver="ecc",pin_mm=[10,0,0]),
                dict(id="wheel",parts=["C"],type="revolute",origin_mm=[0,0,0],axis="Z",ratio=8),
                dict(id="tip",parts=["D"],type="prismatic",axis="X",driver="guide",parent="wheel"),
                dict(id="cover",parts=["E"],type="fixed",parent="tip"),
                dict(id="housing",parts=["F"],type="fixed"),
                dict(id="case",parts=["G"],type="fixed",parent="housing")]
        coarse=self.run_model(joints,span=[0,180],n=2)["motions"][0]
        many=self.run_model(joints,span=[0,180],n=501)["motions"][0]["frames"]
        self.assertEqual(set(coarse["parts"]),set("ABCDE"))
        self.assertEqual(set(coarse["frames"][1]["transforms"]),set("ABCDE"))
        for k in "DE":
            p=[point(f["transforms"][k],[0,0,0])for f in many]
            path=sum(math.dist(a,b)for a,b in zip(p,p[1:]))
            self.assertGreater(path,150.)
            self.assertLess(path,displacement(coarse["segment_bounds"][0][k],[0,0,0]))

    def test_tables_preserve_reversals_and_detect_missing_evidence(self):
        table=[[0,0],[12,16],[70,-7],[90,2]]
        j=dict(id="stage",parts=["A"],type="prismatic",axis="X",table=table)
        result=self.run_model([j],n=2)
        self.assertEqual([r["q"] for r in result["motions"][0]["frames"]],[0,12,70,90])
        self.assertEqual([s["A"]["translation_mm"]for s in result["motions"][0]["segment_bounds"]],[16,23,9])
        j.update(limits=[-20,10])
        self.assertEqual(self.run_model([j],n=2)["status"],"blocked")
        j["table"]=[[0,5],[90,2]]
        self.assertEqual(self.run_model([j])["status"],"unknown")
        self.assertEqual(self.run_model([dict(id="no_axis",parts=["F"],type="auto")])["status"],"unknown")

    def test_branch_continuity_and_singular_link(self):
        rows=[dict(id="turn",type="revolute",axis="Z",origin_mm=[1,1,1],parts=["A"]),
              dict(id="arm",type="slot_rocker",driver="turn",axis="Z",pin_mm=[7,1,1],
                   origin_mm=[2,1,1],parts=["B"])]
        model=self.run_model(rows,span=(0,360),n=37)["motions"][0]
        self.assertAlmostEqual(model["frames"][-1]["values"]["arm"],360)
        self.assertTrue(all(s["B"] is not None for s in model["segment_bounds"]))
        rows[1]["origin_mm"]=[1,7,1]
        self.assertEqual(self.run_model(rows)["status"],"blocked")
        rows[1]["driver"]="arm"
        self.assertEqual(self.run_model(rows)["status"],"unknown")

    @unittest.skipUnless(importlib.util.find_spec("build123d"),"optional CAD runtime")
    def test_step_circular_bores_and_slots_are_candidates(self):
        import build123d as bd
        panel=bd.Box(35,24,3)
        opening=bd.Box(10,4,8)+bd.Pos(5,0,0)*bd.Cylinder(2,8)+bd.Pos(-5,0,0)*bd.Cylinder(2,8)
        panel=panel-opening-bd.Pos(11,0,0)*bd.Cylinder(2,8)
        for pid,shape in [("A",panel),("B",bd.Cylinder(1.8,10)),("C",bd.Pos(11,0,0)*bd.Cylinder(1.8,8))]:
            f=self.root/(pid+".step")
            bd.export_step(shape,f)
            self.parts[pid].update(file=f.name,sha256=sha(f))
        j=dict(id="possible",type="auto",parts=["A"])
        report=self.run_model([j],geometry=["A","B","C"])
        self.assertEqual(report["status"],"unknown")
        self.assertEqual(report["motions"],[])  # No silent choice between rotation and translation.
        self.assertEqual({v["type"]for v in report["candidates"]},{"revolute","prismatic"})
        slide=next(v for v in report["candidates"] if v["type"]=="prismatic")
        self.assertAlmostEqual(slide["travel_mm"],10.)
        self.assertAlmostEqual(abs(slide["axis"][0]),1.)
        self.assertAlmostEqual(slide["diametral_gap_mm"],.4)


if __name__=="__main__":
    unittest.main()
