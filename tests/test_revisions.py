"""Targeted guards for parameter intersection, re-use, sample scope and version drift."""
import sys, unittest, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"skills/simplecam/scripts"))
from simplecam.review import evaluate
from simplecam.common import read,save

class Revision(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder=Path(folder.name)
        self.case=read(ROOT/"examples/fixture/concept.json")

    def run_case(self, prev=None):
        save(self.folder/"design-input.json",self.case)
        return evaluate(self.folder/"design-input.json",self.folder,"plan",previous=prev)

    def test_no_edit_on_missing_or_incompatible_limits(self):
        f=self.case["fits"][0]
        f["values_mm"][0]=5.4
        f["parameter"]["limits_mm"]=[4,5.2]
        r=self.run_case()
        self.assertEqual(r["questions"]["fit"]["status"],"blocked")
        self.assertFalse(r["edits"]["assignments"])
        del f["parameter"]["limits_mm"]
        r=self.run_case()
        self.assertEqual(r["questions"]["fit"]["status"],"unknown")
        self.assertFalse(r["edits"]["assignments"])

    def test_stock_and_no_silent_fit_reuse(self):
        r=self.run_case()
        self.assertEqual(r["edits"]["assignments"][0]["mode"],"proposal")
        self.case["parts"][0]["sku"]="changed"
        self.case["fits"][0]["values_mm"][0]=5.375
        r=self.run_case(self.folder/"report.json")
        self.assertEqual(r["changes"]["stock_violations"],["pin"])
        self.assertEqual(r["changes"]["fit_changed"],["seat"])
        self.assertEqual(r["questions"]["make"]["status"],"blocked")
        self.assertTrue(all(x["disposition"]=="review" for x in r["changes"]["history"]))

    def test_first_article_scope(self):
        p=self.case["parts"][1]
        p["sha256"]="c"*64
        self.case["fits"][0]["values_mm"][0]=5.375
        scope=self.run_case()["sample_scopes"]["sleeve"]
        self.case["samples"]=[dict(id="m1",part="sleeve",scope=scope,feature="bore",
                                   nominal_mm=5.375,measured_mm=5.18,accepted_mm=[5.3,5.45])]
        self.assertEqual(self.run_case()["questions"]["fit"]["status"],"blocked")
        p["material"]="PLA"
        report=self.run_case()
        self.assertEqual(report["questions"]["fit"]["status"],"unknown")
        self.assertIn("sample.obsolete",{f["code"] for f in report["findings"]})

    def test_other_process_has_no_fdm_limits(self):
        self.case["machine"]=dict(model="mill",process="cnc")
        report=self.run_case()
        self.assertNotIn("wall_screen_mm",report["design"])
        self.assertEqual(report["questions"]["make"]["status"],"unknown")

if __name__=="__main__":
    unittest.main()
