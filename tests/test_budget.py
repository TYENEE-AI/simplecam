"""Small targeted probes. No CAD process or network required."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"skills/simplecam/scripts"))
from simplecam import fits, capability
from simplecam.manufacture import rotation

class Budget(unittest.TestCase):
    def setUp(self):
        self.ctx={"parts":{"socket":{"stock":False},"shaft":{"stock":True}},
                  "profile":{"tolerances":{"printed":.1,"stock":.05,"offset":.05}}}
        self.op=dict(id="pair",parts=["socket","shaft"],model="pair",values_mm=[5.3,5.0])

    def one(self,**changes):
        return fits.check({"fits":[{**self.op,**changes}]},self.ctx)[0]

    def test_bounds_both_sides(self):
        self.assertEqual(self.one()["status"],"unknown")
        self.assertEqual(self.one(min_mm=.05,max_mm=.45)["status"],"pass")
        result=self.one(min_mm=.05,max_mm=.4)
        self.assertEqual(result["code"],"fit.empty")
        self.assertEqual(result["budget_mm"]["first_min_mm"],5.3)
        self.assertEqual(result["budget_mm"]["first_max_mm"],5.25)

    def test_lost_or_changed_evidence(self):
        specials=fits.check({"fits":[{**self.op,"kind":"spline","min_mm":.05,"max_mm":.45}]},self.ctx)
        self.assertIn(("fit.profile","unknown"),{(x["code"],x["status"]) for x in specials})
        self.ctx["profile"]["tolerances"].pop("offset")
        self.assertEqual(self.one()["code"],"fit.data")
        self.assertEqual(self.one(source_hashes={"shaft":"stale"})["code"],"fit.stale")

    def test_no_implicit_stock_edit(self):
        self.assertFalse(rotation([[-1,0,0],[0,1,0],[0,0,1]]))
        cfg,_=capability.profile(dict(model="custom",nozzle_mm=.4,layer_mm=.2,build_mm=[200,200,200],inset_mm=4))
        plan=dict(parts=[dict(id="plug",stock=False,bounds_mm=[193,20,20],wall_mm=.75,material="PETG")])
        self.assertEqual({r["code"] for r in capability.constraints(plan,cfg)},{"design.envelope","design.wall_mm"})

if __name__=="__main__":
    unittest.main()
