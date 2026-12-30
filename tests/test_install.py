"""No network, no user skill directories. Opt in to the wheel-based install test."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

INSTALLER = Path(__file__).resolve().parents[1] / "install.py"


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="simplecam-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve() / "用户 home"
        self.home.mkdir()
        self.target = self.home / ".agents/skills"
        self.skill = self.target / "simplecam"
        self.runner = self.skill / "scripts/run.py"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        PYTHONPATH=str(self.home), MPLCONFIGDIR=str(self.home / "mpl"),
                        SIMPLECAM_CAD_PYTHON=str(self.home / "missing"))
        (self.home / "numpy.py").write_text("raise RuntimeError('injected module')", encoding="utf8")

    def execute(self, *args, expected=0, env=None):
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *map(str, args)],
                                cwd=self.home, env=env or self.env, capture_output=True,
                                encoding="utf8", errors="replace", timeout=1500)
        self.assertEqual(result.returncode, expected, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout.strip()

    def install(self, *args, expected=0):
        return json.loads(self.execute(INSTALLER, "--json", *args, expected=expected))

    def test_default_lite_and_discovery(self):
        result = self.install("--lite")
        self.assertEqual(Path(result["runner"]), self.runner)
        self.assertFalse((self.skill / ".venv").exists())
        self.assertEqual(self.execute(self.runner, "--version"), result["version"])
        report = json.loads(self.execute(self.runner, "doctor"))
        self.assertEqual(report["status"], "lite")
        self.assertFalse(report["geometry"]["available"])
        self.assertEqual(report["geometry"]["failures"], [])
        self.assertTrue(report["isolated"])
        self.assertFalse(report["tools"]["dfm_python"])
        self.assertFalse(report["external_tools_tested"])
        self.assertFalse(report["physical_release"])
        self.assertNotIn(str(self.home), str(report))
        html = self.home / "test.html"
        self.execute(self.runner, "setup", "--html", html.name)
        self.assertTrue(html.is_file())
        for command in ("demo", "inspect", "receive"):
            self.execute(self.runner, command, "--help")
            msg = json.loads(self.execute(self.runner, command, "--out", "absent", expected=2))
            self.assertEqual(msg["reason"], "geometry_required")
            self.assertIn("--upgrade", msg["next_step"])
            self.assertFalse((self.home / "absent").exists())

    def test_captured_instructions_are_utf8(self):
        # No -X utf8 here. A GUI or agent capturing pipes must get a usable command.
        def captured():
            return subprocess.run([sys.executable, "-I", "-B", str(INSTALLER), "--lite"],
                                  cwd=self.home, env=self.env, capture_output=True,
                                  encoding="utf8", timeout=90)
        ready = captured()
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertIn(str(self.runner), ready.stdout)
        duplicate = captured()
        self.assertEqual(duplicate.returncode, 1)
        self.assertIn("--upgrade", duplicate.stderr)

    def test_upgrade_and_uninstall(self):
        sibling = self.target / "other/SKILL.md"
        sibling.parent.mkdir(parents=True)
        sibling.write_text("keep")
        self.install("--target", self.target, "--lite")
        self.assertEqual(self.install("--lite", expected=1)["status"], "error")
        self.assertEqual(self.install("--upgrade", "--lite")["status"], "upgraded")
        self.assertEqual(self.install("--uninstall")["status"], "uninstalled")
        self.assertFalse(self.skill.exists())
        self.assertEqual(sibling.read_text(), "keep")

    def test_foreign_skill_and_local_edits(self):
        self.skill.mkdir(parents=True)
        source = self.skill / "SKILL.md"
        source.write_text("owner")
        self.install("--upgrade", "--lite", expected=1)
        self.install("--uninstall", expected=1)
        self.assertEqual(source.read_text(), "owner")
        other = self.home / "new"
        self.install("--target", other, "--lite")
        local = other / "simplecam/references/user.md"
        local.write_text("keep")
        self.install("--target", other, "--upgrade", "--lite", expected=1)
        self.install("--target", other, "--uninstall", expected=1)
        self.assertEqual(local.read_text(), "keep")

    def test_forbid_self_install_and_source_deletion(self):
        # Exercise the guard only against a disposable copy.
        temp_install = self.home / "install.py"
        shutil.copyfile(INSTALLER, temp_install)
        self.install("--lite", "--target", self.home / "skills")
        for flag in ("--upgrade", "--uninstall"):
            self.execute(temp_install, "--target", self.home / "skills", flag, "--lite", expected=1)
        self.assertTrue((self.home / "skills/simplecam/SKILL.md").is_file())

    def test_reject_links(self):
        self.target.mkdir(parents=True)
        folder = self.home / "existing"
        folder.mkdir()
        try:
            self.skill.symlink_to(folder, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                raise
            import _winapi
            try:
                _winapi.CreateJunction(str(folder), str(self.skill))
            except PermissionError:
                self.skipTest("host blocks both symlinks and directory junctions")
        self.install("--upgrade", "--lite", expected=1)
        self.install("--uninstall", expected=1)
        self.assertEqual(list(folder.iterdir()), [])

    def test_failed_dependency_install_restores_prior_install(self):
        previous = self.install("--lite")
        marker = self.skill / ".simplecam-install.json"
        before = marker.read_bytes()
        empty = self.home / "empty wheels"
        empty.mkdir()
        self.install("--upgrade", "--wheelhouse", empty, expected=1)
        self.assertEqual(marker.read_bytes(), before)
        self.assertEqual(self.execute(self.runner, "--version"), previous["version"])
        self.assertFalse((self.skill / ".venv").exists())

    @unittest.skipUnless(os.getenv("SIMPLECAM_TEST_WHEELHOUSE"), "offline wheelhouse not provided")
    def test_geometry_from_offline_wheels(self):
        wheels = Path(os.environ["SIMPLECAM_TEST_WHEELHOUSE"]).resolve()
        result = self.install("--wheelhouse", wheels)
        self.assertEqual(result["profile"], "geometry")
        report = json.loads(self.execute(self.runner, "doctor"))
        self.assertEqual(report["status"], "geometry")
        self.assertTrue(report["geometry"]["available"])
        self.assertTrue(report["isolated"])
        python = self.skill / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        script = """
from pathlib import Path
import sys, build123d, manifold3d, OCP, scipy, numpy
assert sys.prefix != sys.base_prefix
for module in (build123d, manifold3d, OCP, scipy, numpy):
    assert Path(module.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
assert abs(build123d.Box(2, 3, 4).volume - 24) < 1e-7
"""
        subprocess.run([str(python), "-I", "-B", "-c", script], cwd=self.home, env=self.env,
                       check=True, timeout=180)
        self.install("--uninstall")
        self.assertFalse(self.skill.exists())


if __name__ == "__main__":
    unittest.main()
