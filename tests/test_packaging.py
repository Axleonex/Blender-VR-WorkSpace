import importlib.util
import pathlib
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location(
    "bvr_packaging", pathlib.Path(__file__).parents[1] / "scripts/package_addon.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Packaging(unittest.TestCase):
    def setUp(self):
        scratch = pathlib.Path(__file__).parents[1] / "docs/evidence/software/tmp"
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = pathlib.Path(self.temp.name)
        pkg = self.root / "bvr_workspatial"
        pkg.mkdir()
        (pkg / "__init__.py").write_text('"""Provisional."""\n')
        (pkg / "example.py").write_text("VALUE = 1\n")
        (pkg / "machine-secret.txt").write_text("must not enter bundle")
        (pkg / "__pycache__").mkdir()
        (pkg / "__pycache__/junk.pyc").write_bytes(b"not source")

    def tearDown(self):
        self.temp.cleanup()

    def test_contract_archive_reproducible_and_honest(self):
        one = module.build(self.root, self.root / "one.zip", True)
        two = module.build(self.root, self.root / "two.zip", True)
        self.assertEqual(one["archive_sha256"], two["archive_sha256"])
        self.assertFalse(one["hardware_qualified"])
        with zipfile.ZipFile(self.root / "one.zip") as z:
            self.assertNotIn("bvr_workspatial/machine-secret.txt", z.namelist())
            self.assertIn(b"NOT an installable", z.read("README.txt"))

    def test_expanded_archive_requires_actual_gates(self):
        (self.root / "docs/execution").mkdir(parents=True)
        (self.root / "docs/execution/STATE.json").write_text(
            '{"phases":{"1":{"gate_passed":false}}}')
        with self.assertRaisesRegex(ValueError, "all eight"):
            module.build(self.root, self.root / "addon.zip", qualified=True)

    def test_candidate_does_not_claim_qualification_or_require_future_trials(self):
        pkg = self.root / "bvr_workspatial"
        (pkg / "__init__.py").write_text("def register(): pass\ndef unregister(): pass\n")
        (pkg / "blender_manifest.toml").write_text(
            'id = "bvr_workspatial"\ntype = "add-on"\n'
            'license = ["SPDX:GPL-3.0-or-later"]\nblender_version_min = "5.2.0"\n')
        (self.root / "docs/execution").mkdir(parents=True)
        (self.root / "docs/execution/STATE.json").write_text('{"phases":{}}')
        (self.root / "docs").mkdir(exist_ok=True)
        for rel in ("LICENSE", "README.md", "docs/USER-GUIDE.md", "docs/COMPATIBILITY.md", "docs/execution/HARDWARE-HANDOFF.md"):
            (self.root / rel).write_text("Synthetic packaging fixture only")
        report = module.build(self.root, self.root / "candidate.zip")
        self.assertFalse(report["hardware_qualified"])
        self.assertEqual(report["kind"], "unqualified-candidate-expanded-addon")
        with zipfile.ZipFile(self.root / "candidate.zip") as z:
            self.assertIn("blender_manifest.toml", z.namelist())
            self.assertIn("SOURCE-MANIFEST.json", z.namelist())
            self.assertIn("docs/execution/HARDWARE-HANDOFF.md", z.namelist())

    def test_expanded_gate_rejects_missing_stale_and_incomplete_evidence(self):
        with self.assertRaisesRegex(ValueError,"Missing or stale"):
            module.require_expansion_evidence(self.root,{},"current")
        state={"expansion":{"qualified_source_sha256":"old"}}
        with self.assertRaisesRegex(ValueError,"stale"):
            module.require_expansion_evidence(self.root,state,"current")
        state["expansion"]["qualified_source_sha256"]="current"
        with self.assertRaisesRegex(ValueError,"R1"):
            module.require_expansion_evidence(self.root,state,"current")

    def test_bad_source_rejected_and_archive_not_written(self):
        (self.root / "bvr_workspatial/example.py").write_text("def broken(:")
        with self.assertRaises(SyntaxError):
            module.build(self.root, self.root / "bad.zip", True)
        self.assertFalse((self.root / "bad.zip").exists())

    def test_output_scope_and_overwrite_guard(self):
        with self.assertRaisesRegex(ValueError, "inside workspace"):
            module.build(self.root, self.root.parent / "escape.zip", True)
        module.build(self.root, self.root / "one.zip", True)
        with self.assertRaises(FileExistsError):
            module.build(self.root, self.root / "one.zip", True)


if __name__ == "__main__":
    unittest.main()
