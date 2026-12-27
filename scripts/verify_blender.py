"""Software-only native verification; never starts an XR session or claims hardware."""
import bpy
import importlib.util
import json
import pathlib
import sys
import traceback
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs/evidence/software/BLENDER-RESULTS.json"

def main():
    report = {"blender": bpy.app.version_string, "build_hash": bpy.app.build_hash.decode(),
              "hardware_tested": False, "started_ns": time.time_ns(), "tests": []}
    import bvr_workspatial
    try:
        bvr_workspatial.register()
        bvr_workspatial.unregister()
        bvr_workspatial.register()
        report["tests"].append({"name": "registration-repeated", "passed": True})
    except Exception:
        report["tests"].append({"name": "registration-repeated", "passed": False,
                                "traceback": traceback.format_exc()})
    for path in sorted((ROOT / "tests/blender").glob("test_*.py")):
        try:
            spec = importlib.util.spec_from_file_location("bvr_test_" + path.stem, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if not hasattr(module, "run"):
                import unittest
                suite = unittest.defaultTestLoader.loadTestsFromModule(module)
                result = unittest.TextTestRunner(verbosity=2).run(suite)
                report["tests"].append({"name": path.name, "passed": result.wasSuccessful() and result.testsRun > 0,
                                        "cases": result.testsRun})
                continue
            result = module.run(bpy.context)
            report["tests"].append({"name": path.name, "passed": True, "result": result})
        except Exception:
            report["tests"].append({"name": path.name, "passed": False,
                                    "traceback": traceback.format_exc()})
    try:
        bvr_workspatial.unregister()
        report["tests"].append({"name": "final-teardown", "passed": True})
    except Exception:
        report["tests"].append({"name": "final-teardown", "passed": False,
                                "traceback": traceback.format_exc()})
    from scripts.package_addon import source_files, fingerprint
    report["source_sha256"] = fingerprint(ROOT, source_files(ROOT))
    report["passed"] = all(t["passed"] for t in report["tests"])
    report["completed_ns"] = time.time_ns()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2, default=str))
    print("BVR_NATIVE_RESULT " + json.dumps(report, default=str))
    return report

if __name__ == "__main__":
    result = main()
    if not result["passed"]:
        raise RuntimeError("BVR software verification failed; see BLENDER-RESULTS.json")
