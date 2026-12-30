"""STEP depth envelopes, signed shaft coordinates and extraction tests."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import build123d as bd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"skills/simplecam/scripts"))
from simplecam.common import save, sha
from simplecam.drive_section import verify

I = [[int(i == j) for i in range(4)] for j in range(4)]
Q = [[0,-1,0,0],[1,0,0,0],[0,0,1,0],[0,0,0,1]]


def double(d, f, h):
    return bd.Cylinder(d/2,h) & bd.Box(f,2*d,h)


class DepthTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pin = double(6,4,8)
        self.hub = bd.Pos(0,0,3)*(bd.Cylinder(7,6)-double(6.5,4.5,8))
        self.link = dict(id="key", shaft="motor::output", hub="gear", motion="spin",
                         diameter_fit="D", flat_fit="F", end_float_mm=.1, min_overlap_mm=3.8)
        joint = dict(id="axle", type="revolute", parts=["gear"], port=dict(part="motor",id="output"))
        self.motion = dict(id="spin",joints=[joint])
        self.frames = [dict(port_transforms={"motor::output":m}, transforms={"gear":m}) for m in (I,Q)]
        self.route = [[0,0,30],[0,0,0]]
        self.fits = []
        for ident,span,width in (("D","Y",6),("F","X",4)):
            values = [width+.5,width]
            features = [dict(part=k,hole=hole,axis="Z",span=span,center=[0,0,2],mm=size)
                        for k,hole,size in zip(["gear","motor"],[True,False],values)]
            self.fits.append(dict(id=ident,model="pair",features=features,
                                  parts=["gear","motor"],values_mm=values))

    def run_check(self, expected):
        parts = {}
        for pid,body in [("gear",self.hub), ("motor",self.pin)]:
            step = self.root/(pid+".step")
            bd.export_step(body,step)
            parts[pid] = dict(id=pid,file=step.name,sha256=sha(step),matrix_mm=I)
        port = dict(id="output",point_mm=[0,0,4],axis="Z",type="double_flat_output",
                    diameter_mm=6,across_flats_mm=4,flat_normal="X",projection_mm=8)
        save(self.root/"interface.json",dict(sha256=parts["motor"]["sha256"],interfaces=[port]))
        moves = [dict(ids=["motor"],method="base"),dict(ids=["gear"],method="rigid",
                                                       waypoints_mm={"gear":self.route})]
        case = dict(fits=self.fits,assembly=dict(moves=moves),
                    codesign=dict(kinematics=dict(motions=[self.motion])))
        ctx = dict(root=self.root,parts=parts,
                   results=dict(kinematics=dict(motions=[dict(id="spin",frames=self.frames)])))
        report = verify(case,ctx,self.link)
        json.dumps(report,allow_nan=False)
        self.assertEqual(expected,report["status"],report)
        return report

    def test_envelope(self):
        record = self.run_check("pass")
        self.assertAlmostEqual(record["worst_overlap_mm"],3.9)
        self.assertEqual(record["withdrawal"]["reversed_waypoints_mm"],self.route[::-1])

    def test_thin_internal_groove(self):
        self.hub = self.hub - bd.Pos(0,0,.713)*bd.Cylinder(3.8,.027)
        r = self.run_check("blocked")
        self.assertGreater(r["evidence"]["hub"]["missing_mm3"],.001)

    def test_pin_undercut(self):
        self.pin = self.pin - bd.Pos(0,2.86,-.817)*bd.Box(1,.65,.033)
        self.assertGreater(self.run_check("blocked")["evidence"]["shaft"]["missing_mm3"],.001)

    def test_physical_phase(self):
        self.hub = bd.Rot(0,0,90)*self.hub
        self.run_check("blocked")

    def test_physical_offset(self):
        self.hub = bd.Pos(.06,0,0)*self.hub
        self.run_check("blocked")

    def test_blind_socket_end_float_collision(self):
        # The blind bottom at Z=4.08 clears the tip at Z=4 but not 0.10 mm inward float.
        self.hub = self.hub + bd.Pos(0,0,5.04)*bd.Cylinder(5,1.92)
        result = self.run_check("blocked")
        self.assertEqual(result["withdrawal"]["issues"][0]["status"],"blocked")

    def test_fake_shaft_end(self):
        self.pin = bd.Pos(0,0,.2)*double(6,4,8.4)
        self.assertGreater(self.run_check("blocked")["evidence"]["shaft"]["intrusion_mm3"],.01)

    def test_stale_feature(self):
        self.fits[0]["source_hashes"] = {"gear":"stale"}
        self.assertIn("stale",self.run_check("unknown")["reason"])

    def test_no_exit(self):
        self.route[0] = [0,0,3]
        self.run_check("blocked")

    def test_lost_engagement(self):
        self.link["end_float_mm"] = .9
        self.assertLess(self.run_check("blocked")["reserve_mm"],0)

    def test_motion_disagrees(self):
        self.frames[1]["transforms"]["gear"] = I
        self.run_check("blocked")

    def test_unmodelled_section(self):
        self.link["profile"] = {"kind":"convex_polygon"}
        self.run_check("unknown")


if __name__ == "__main__":
    unittest.main()
