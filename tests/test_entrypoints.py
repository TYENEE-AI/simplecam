"""New user paths. No CAD applications or network access required."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SKILL = Path(__file__).resolve().parents[1] / "skills/simplecam"
RUNNER = SKILL / "scripts/run.py"


class EntryPointTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def failed_call(self, *args):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(RUNNER), *map(str, args)],
            cwd=self.work, env=dict(os.environ, PATH="", HOME=str(self.work),
                                    USERPROFILE=str(self.work), MPLCONFIGDIR=str(self.work / "mpl")),
            capture_output=True, encoding="utf8", errors="replace", timeout=90,
        )
        self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        message = json.loads(result.stdout)
        self.assertTrue(message["error"])
        self.assertFalse(message["physical_release"])
        return message

    def test_missing_cad_does_not_reserve_output_folder(self):
        for _ in range(2):
            msg = self.failed_call("demo", "simplecad", "--out", "sample")
            self.assertIn("sca", msg["error"])
            self.assertFalse((self.work / "sample").exists())

    @unittest.skipUnless(importlib.util.find_spec("build123d"), "geometry environment required")
    def test_invalid_step_returns_one_json_message(self):
        bad = self.work / "broken.step"
        bad.write_text("Invalid STEP", encoding="ascii")
        message = self.failed_call("inspect", bad, "--profile",
                                   SKILL / "assets/examples/profile.json", "--out", "check")
        self.assertNotEqual(message["reason"], "missing_dependency")
        self.assertFalse((self.work / "check").exists())


if __name__ == "__main__":
    unittest.main()
