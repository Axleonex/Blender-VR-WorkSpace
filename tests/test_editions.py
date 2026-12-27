"""Offline adapter availability, provenance, package and input regressions."""
import hashlib
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from zipfile import ZipFile

from bvr_workspatial.integrations.manager import BY_KEY, checked_bvh, issue, owner_issue
from scripts.package_addon import build, edition_sources, source_files, fingerprint

ROOT = Path(__file__).resolve().parents[1]


class Admission(unittest.TestCase):
    def reason(self, key="flatten", **kwargs):
        params = dict(version=(5,2,2), core_only=False, enabled=True, busy="", modules=[],
                      importer=True, target=BY_KEY[key].target, vendor_error="")
        return issue(BY_KEY[key], **(params | kwargs))

    def test_all_available(self):
        for key in BY_KEY:
            self.assertEqual(self.reason(key),"")

    def test_fallback_and_conflicts(self):
        for key in BY_KEY:
            for flag in (dict(core_only=True),dict(enabled=False),dict(version=(5,1)),
                         dict(version=(6,0)),dict(busy="Recording"),dict(busy="Exit VR first"),
                         dict(modules=["bl_ext.local.tracking_toolkit"])):
                self.assertTrue(self.reason(key,**flag))
        self.assertFalse(owner_issue(["io_anim_bvh","bl_ext.user_default.bvr_workspatial"]))

    def test_independent_compatibility(self):
        self.assertTrue(self.reason("bvh",importer=False))
        self.assertFalse(self.reason("tracker",importer=False,vendor_error="missing"))
        self.assertTrue(self.reason("cue",vendor_error="missing"))
        self.assertTrue(self.reason("circle",target="CAMERA"))

    def test_motion_guards(self):
        valid = ("HIERARCHY\nROOT Hip\n{\nCHANNELS 3 Xrotation Yrotation Zrotation\n}\n"
                 "MOTION\nFrames: 1\nFrame Time: 0.04\n1 2 3\n")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"test.bvh"
            path.write_text(valid)
            self.assertEqual(checked_bvh(path),str(path.resolve()))
            for a,b in (("0.04","nan"),("0.04","0"),("1 2 3","nan 2 3"),
                        ("1 2 3","1 2"),("Frames: 1","Frames: 18001"),("HIERARCHY","bad")):
                path.write_text(valid.replace(a,b))
                with self.assertRaises(ValueError):
                    checked_bvh(path)


class Editions(unittest.TestCase):
    def test_common_source(self):
        files = source_files(ROOT)
        core, c = edition_sources(ROOT,files,"Core")
        ext, e = edition_sources(ROOT,files,"Extended")
        self.assertNotEqual(c,e)
        self.assertEqual(e, fingerprint(ROOT, files))
        self.assertFalse(any(name.startswith("integrations/") for name in core))
        for name, payload in core.items():
            if name not in {"__init__.py","blender_manifest.toml"}:
                self.assertEqual(payload,ext[name])
        with self.assertRaises(ValueError):
            edition_sources(ROOT,files,"other")

    def test_candidates(self):
        scratch = ROOT/"docs/evidence/software/tmp"
        scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            for edition in ("Core","Extended"):
                file = Path(tmp)/(edition+".zip")
                result = build(ROOT,file,edition=edition)
                self.assertFalse(result["hardware_qualified"])
                with ZipFile(file) as z:
                    manifest = json.loads(z.read("SOURCE-MANIFEST.json"))
                    self.assertEqual(manifest["edition"],edition)
                    metadata = tomllib.loads(z.read("blender_manifest.toml").decode())
                    self.assertEqual(metadata["id"], "bvr_workspatial")
                    self.assertEqual(metadata["name"], "Blender VR WorkSpace " + edition)
                    self.assertIn(b"Blender VR WorkSpace", z.read("README.md"))
                    self.assertFalse(manifest["hardware_qualified"])
                    self.assertNotIn(b"repository-only",z.read("README.md"))
                    self.assertNotIn("docs/execution/STATE.json",z.namelist())
                    for name in z.namelist():
                        if name.endswith((".md",".json")):
                            self.assertNotRegex(z.read(name),rb"(?i)DESKTOP-[a-z0-9]{7}|[a-z]:[\\/]+Users[\\/]")
                    self.assertEqual("third_party/extended.lock.json" in z.namelist(),edition=="Extended")
                    self.assertEqual("integrations/vendor.py" in z.namelist(),edition=="Extended")
                    for name,digest in manifest["files"].items():
                        self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),digest)
                self.assertEqual(result["archive_sha256"],build(ROOT,Path(tmp)/("copy"+file.name),
                                                                edition=edition)["archive_sha256"])
                with self.assertRaises(ValueError):
                    build(ROOT,Path(tmp)/"qualified.zip",qualified=True,edition=edition)
