"""Offline UI contracts, including the standard-library-only install."""
from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1] / "skills/simplecam"
sys.path.insert(0, str(SKILL / "scripts"))
from simplecam import capability, presentation, review
from simplecam.common import digest, read, save, sha

PROFILE = SKILL / "assets/examples/profile.json"


def payload(file):
    html = file.read_text(encoding="utf8")
    return json.loads(html.split('<script id="payload" type="application/json">')[1].split("</script>")[0])


def seal(doc):
    doc = deepcopy(doc)
    doc.pop("report_sha256", None)
    return dict(doc, report_sha256=digest(doc))


class PresentationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="simplecam ui ")
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.page = self.out / "评审.html"

    def test_setup_configuration_round_trip(self):
        result = presentation.setup(self.page)
        self.assertIs(result["physical_release"], False)
        form = payload(self.page)
        self.assertEqual(form["config"], read(PROFILE))
        self.assertEqual(set(form["catalog"]), set(capability.library()))
        original = form["config"]
        for model, printer in form["catalog"].items():
            for mode, build in printer["build_modes_mm"].items():
                m = dict(original["machine"], model=model, build_mm=build, mode=mode)
                custom = dict(original, machine=m)
                self.assertEqual(presentation.load_profile(custom), custom)
        custom = deepcopy(original)
        custom["machine"].pop("mode")
        custom["machine"].update(model="自定义 FDM", build_mm=[300, 200, 180])
        save(self.out / "custom.json", custom)
        presentation.setup(self.page, initial=self.out / "custom.json")
        self.assertEqual(payload(self.page)["config"], custom)
        self.assertEqual(capability.profile(custom["machine"])[0]["usable_mm"], [290, 190, 180])

    def test_config_rejects_overclaims_and_bad_dimensions(self):
        cfg = read(PROFILE)
        for bad in ({"mode":"combined"}, {"mode":None}, {"model":""}, {"build_mm":[20, 30]},
                    {"build_mm":[99999, 10, 30]}, {"build_mm":[100, 100, -1]}, {"layer_mm":True},
                    {"layer_mm":0.4}, {"nozzle_mm":float("nan")}, {"inset_mm":128},
                    {"tolerances":{}}, {"tolerances":dict(cfg["machine"]["tolerances"], printed=-1)},
                    {"plate":" "}, {"sources":{"model":"measured"}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                presentation.load_profile(dict(cfg, machine=dict(cfg["machine"], **bad)))
        for extra in ({"calibrated":0}, {"calibrated":True}, {"material":"\n"}, {"physical_release":True}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                presentation.load_profile(dict(cfg, **extra))
        with self.assertRaises(ValueError):
            presentation.setup(self.out / "bad.json")

    def build(self):
        case = read(SKILL / "assets/slider.case.json")
        case["project"] = '</script><img src=x onerror="alert(1)"> & 试验'
        path = self.out / "input.json"
        save(path, case)
        result = review.evaluate(path, self.out / "plan", stage="plan")
        return case, result

    def test_escaping_and_no_geometry_inferred(self):
        c, r = self.build()
        output = presentation.report(r, self.page)
        self.assertEqual(output["previews"], 0)
        self.assertEqual(output["physical_release"], False)
        html = self.page.read_text(encoding="utf8")
        self.assertIn("default-src 'none'", html)
        self.assertNotIn(c["project"], html)
        self.assertNotIn(".innerHTML", html)
        self.assertNotIn("{{data}}", html)
        self.assertEqual(payload(self.page)["project"], c["project"])
        output = presentation.report(self.out / "plan/report.json", self.page, case=self.out / "input.json")
        self.assertEqual(output["previews"], 2)
        model = payload(self.page)
        self.assertEqual(model["parts"]["carrier"]["box"], c["parts"][0]["aabb_mm"])
        self.assertEqual(model["questions"], r["questions"])
        self.assertEqual(len(model["findings"]), len(r["findings"]))

    def test_wrong_case_previous_or_report_rejected(self):
        c, r = self.build()
        for invalid in ({"case":dict(c, revision="changed")}, {"previous":dict(r, stage="check")},
                        {"previous":seal(dict(r, project="other"))}):
            with self.subTest(argv=tuple(invalid)), self.assertRaises(ValueError):
                presentation.report(r, self.page, **invalid)
        for bad in (dict(r, findings=[]), seal(dict(r, physical_release=True)), seal(dict(r, stage="unsupported"))):
            with self.assertRaises(ValueError):
                presentation.report(bad, self.page)
        self.assertFalse(self.page.exists())

    def test_plan_to_check_keeps_changed_and_missing_scope(self):
        c, r = self.build()
        old = deepcopy(r)
        old["edits"]["assignments"] = [dict(interfaces=["fit"], name="width", part="carrier", old_mm=3, new_mm=4)]
        old["findings"].append(dict(question="fit", status="blocked", code="fit.nominal",
                                     target="fit", parts=["carrier"], budget_mm=dict(low=-.3, high=.3)))
        c["fits"] = [dict(id="fit", values_mm=[3.8, 3], parameter=dict(index=0, name="width", part="carrier"))]
        r["findings"].append(dict(question="fit", status="pass", code="fit.budget", target="fit",
                                  parts=["carrier"], budget_mm=dict(low=.5, high=1.1)))
        current = seal(dict(r, stage="check", revision="revised", case_sha256=digest(c)))
        presentation.report(current, self.page, case=c, previous=seal(old))
        delta = payload(self.page)["comparison"]
        self.assertEqual(delta["before"]["stage"], "plan")
        self.assertEqual(delta["edits"][0]["mm"], 3.8)  # current declaration, not the 4 mm suggestion
        self.assertEqual(delta["budgets"][0]["after"]["budget_mm"]["low"], .5)
        self.assertIn("lost_evidence", {x["change"] for x in delta["changes"]})

    @unittest.skipUnless(find_spec("build123d"), "requires geometry install")
    def test_step_preview_requires_matching_digest(self):
        import build123d as bd
        path = self.out / "local-shape.step"
        bd.export_step(bd.Box(4, 5, 3), path)
        c, r = self.build()
        part = c["parts"][0]
        part.pop("geometry")
        part.update(file=str(path), sha256=sha(path),
                    matrix_mm=[[int(i == j) for j in range(4)] for i in range(4)])
        r = seal(dict(r, case_sha256=digest(c)))
        presentation.report(r, self.page, case=c)
        self.assertEqual(len(payload(self.page)["parts"]["carrier"]["mesh"]), 2)
        self.assertNotIn(path.name, self.page.read_text(encoding="utf8"))
        path.write_text("changed", encoding="utf8")
        missing = presentation.report(r, self.page, case=c)
        self.assertEqual(missing["unavailable"], ["carrier"])
        self.assertNotIn("mesh", payload(self.page)["parts"]["carrier"])
        self.assertNotIn("box", payload(self.page)["parts"]["carrier"])


if __name__ == "__main__":
    unittest.main()
