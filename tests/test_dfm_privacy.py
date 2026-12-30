"""Worker errors may reach an HTML report. Only render public diagnostics."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/simplecam/scripts"))
from simplecam import manufacture
from simplecam.common import sha


class WorkerPrivacy(unittest.TestCase):
    def test_diagnostics_do_not_echo_worker_paths_or_output(self):
        marker = "private-fixture"
        command = [marker + "/python"]
        failures = [
            (subprocess.CompletedProcess(command, 7, stderr=marker.encode()), "退出码 7"),
            (FileNotFoundError(2, marker, command[0]), "SIMPLECAM_CAD_PYTHON"),
            (subprocess.TimeoutExpired(command, 300, stderr=marker.encode()), "300 秒"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / (marker + ".step")
            path.write_bytes(b"placeholder")
            part = dict(id="part", file=path.name, sha256=sha(path), stock=False, material="PETG",
                        rotation=[[1,0,0],[0,1,0],[0,0,1]])
            profile = dict(process="fdm", nozzle_mm=.4, layer_mm=.2, build_mm=[200,200,200])
            for failure, hint in failures:
                with self.subTest(hint=hint), patch.object(manufacture, "interpreter", return_value=command[0]), \
                        patch.object(subprocess, "run", side_effect=[failure]):
                    rows, extra = manufacture.inspect(part, dict(root=path.parent, profile=profile), rerun=True)
                    self.assertEqual(extra, {})
                    self.assertEqual((rows[0]["status"], rows[0]["code"]), ("unknown", "dfm.missing"))
                    self.assertIn(hint, rows[0]["detail"])
                    self.assertNotIn(marker, json.dumps(rows))

    def test_success_payload_preserved(self):
        result = subprocess.CompletedProcess([], 0, stdout=b'{"engine":"example"}')
        with patch.object(manufacture, "interpreter", return_value="python"), \
                patch.object(subprocess, "run", return_value=result):
            self.assertEqual(manufacture.live({}), {"engine": "example"})
