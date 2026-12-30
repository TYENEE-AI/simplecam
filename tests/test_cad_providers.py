"""Unit tests are offline. Set SIMPLECAM_LIVE_CAD=all to exercise real CAD tools."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/simplecam/scripts"))
from simplecam import cad_providers as cad
from simplecam.common import sha


class AdapterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="装配 复核 ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def product(self):
        path = self.root / "part & original.sc"
        with ZipFile(path, "w") as archive:
            archive.writestr("document.json", "{}")
        return path

    def test_closed_inputs(self):
        invalid = [("unknown", {}), ("../cad", {}), ("solidcraft", {"part": "../pin"}),
                   ("simplecad", {"part": "pin", "bore_mm": 5.3})]
        invalid += [("text-to-cad", {"bore_mm": x}) for x in
                    (None, True, "5.2", "5 --help", float("nan"), float("inf"), -1, 0, 14)]
        with patch.object(cad, "_run") as run:
            for provider, args in invalid:
                with self.subTest(provider=provider, args=args), self.assertRaises(ValueError):
                    cad.build_demo(provider, self.root, **args)
            run.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_export_does_not_run_scripts(self):
        with patch.object(cad, "_run") as run:
            for provider, name in [("text-to-cad", "--help"), ("text-to-cad", "model.py"),
                                   ("simplecad", "model.py"), ("simplecad", "model.scadpkg"),
                                   ("solidcraft", "recipe.json"), ("solidcraft", "recipe.sc")]:
                file = self.root / name
                file.write_text('{"commands":[]}', encoding="utf-8")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    cad.export_step(provider, self.root / "out", product=str(file))
            run.assert_not_called()
        self.assertFalse((self.root / "out").exists())

    def test_existing_output_untouched(self):
        source = self.product()
        sentinel = self.root / "model.step"
        sentinel.write_bytes(b"earlier design")
        with patch.object(cad, "_run") as run, self.assertRaises(ValueError):
            cad.export_step("solidcraft", self.root, product=source)
        run.assert_not_called()
        self.assertEqual(sentinel.read_bytes(), b"earlier design")

    def test_owner_requires_explicit_matching_file(self):
        with patch.object(cad, "_run") as run:
            for provider, name in [("unknown", "model.py"), ("text-to-cad", "commands.json"),
                                   ("simplecad", "model.scadpkg"), ("solidcraft", "model.py")]:
                path = self.root / name
                path.write_text("{}", encoding="utf-8")
                with self.subTest(provider=provider), self.assertRaises(ValueError):
                    cad.build_owned(provider, self.root / "out", source=path)
            run.assert_not_called()
        self.assertFalse((self.root / "out").exists())

    def test_owner_preserves_original_and_detects_modified_snapshot(self):
        source = self.root / "original.py"
        source.write_text("original", encoding="utf-8")

        def modify_copy(provider, folder, *args):
            self.assertEqual(args[1], "model.py")
            (folder / "model.py").write_text("changed", encoding="utf-8")
            (folder / "model.scadpkg").write_bytes(b"package")

        with patch.object(cad, "_run", modify_copy), patch.object(cad, "export_step"):
            with self.assertRaises(ValueError):
                cad.build_owned("simplecad", self.root / "out", source=source)
        self.assertEqual(source.read_text(encoding="utf-8"), "original")

    def test_changed_product_and_empty_export_rejected(self):
        for condition in ("missing", "wrong format", "changed"):
            source = self.product()

            def simulate(provider, folder, *args):
                if condition == "changed":
                    source.write_bytes(b"updated")
                if condition != "missing":
                    (folder / "model.step").write_bytes(
                        b"ISO-10303-21;" if condition == "changed" else b"invalid")

            with self.subTest(condition=condition), patch.object(cad, "_run", simulate):
                with self.assertRaises(ValueError):
                    cad.export_step("solidcraft", self.root / condition, product=source)

    def test_process_boundary(self):
        source = self.product()
        with patch.object(cad, "executable", return_value="solidcraft-cli"), \
             patch.object(cad.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 12, b"preview-secret", b"preview-secret")
            with self.assertRaises(ValueError) as error:
                cad.export_step("solidcraft", self.root / "export", product=source)
            self.assertNotIn("preview-secret", str(error.exception))
            args, options = run.call_args
            self.assertIn(str(source.resolve()), args[0])
            self.assertIs(options["shell"], False)
            self.assertNotIn("PYTHONPATH", options["env"])

    def test_document_id_must_be_unique(self):
        uid = "12345678-0000-0000-0000-012345678900"
        for index, reply in enumerate(("", f"id: {uid} command", f"id: {uid}\nid: {uid}")):
            with patch.object(cad, "_run", return_value=reply) as run, self.assertRaises(ValueError):
                cad.build_demo("text-to-cad", self.root / str(index))
            self.assertEqual(run.call_count, 1)


# Opt in explicitly. No automatic installation, service start or simulated CAD fallback.
_requested = os.environ.get("SIMPLECAM_LIVE_CAD")
if _requested:
    class LiveTests(unittest.TestCase):
        def test_real_rebuild(self):
            providers = cad.ENGINES if _requested == "all" else [_requested]
            for provider in providers:
                with self.subTest(provider=provider), tempfile.TemporaryDirectory(prefix="原生 联动 ") as tmp:
                    folder = Path(tmp)
                    pin = cad.build_demo(provider, folder, part="pin")
                    before = cad.build_demo(provider, folder)
                    after = cad.build_demo(provider, folder / "修改 1", bore_mm=5.45)
                    for refs in (pin, before, after):
                        for ref in refs.values():
                            self.assertEqual(sha(ref["file"]), ref["sha256"])
                    self.assertNotEqual(before["native"]["sha256"], after["native"]["sha256"])
                    with self.assertRaises(ValueError):
                        cad._verify_demo(before["step"]["file"], 14, 8, 0, 5.45)


if __name__ == "__main__":
    unittest.main()
