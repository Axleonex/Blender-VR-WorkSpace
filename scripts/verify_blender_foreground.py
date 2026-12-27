"""Finite foreground undo/save checks without XR or headset participation."""
import bpy
import importlib.util
import json
import pathlib
import sys
import traceback
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

def verify():
    report = {"blender": bpy.app.version_string, "hardware_tested": False,
              "background": bpy.app.background, "tests": []}
    try:
        import bvr_workspatial
        bvr_workspatial.register()
        bpy.context.preferences.edit.use_global_undo = True
        for path in sorted((ROOT / "tests/blender").glob("foreground_*.py")):
            try:
                spec = importlib.util.spec_from_file_location(path.stem, path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                # open_mainfile can clear the previous timer's window context.
                # Reacquire the real foreground window, never keep stale RNA.
                window = next(w for w in bpy.context.window_manager.windows
                              if any(a.type=="VIEW_3D" for a in w.screen.areas))
                area = next(a for a in window.screen.areas if a.type=="VIEW_3D")
                region = next(r for r in area.regions if r.type=="WINDOW")
                with bpy.context.temp_override(window=window,area=area,region=region):
                    result = module.run(bpy.context)
                report["tests"].append({"name": path.name, "passed": True, "result": result})
            except Exception:
                report["tests"].append({"name": path.name, "passed": False,
                                        "traceback": traceback.format_exc()})
        if not report["tests"]:
            report["tests"].append({"name": "foreground-coverage", "passed": False,
                                    "reason": "No foreground verifiers"})
        bvr_workspatial.unregister()
    except Exception:
        report["tests"].append({"name": "runner", "passed": False,
                                "traceback": traceback.format_exc()})
    from scripts.package_addon import source_files, fingerprint
    report["source_sha256"] = fingerprint(ROOT, source_files(ROOT))
    report["passed"] = all(t["passed"] for t in report["tests"])
    output = ROOT / "docs/evidence/software/BLENDER-FOREGROUND-RESULTS.json"
    output.write_text(json.dumps(report, indent=2, default=str))
    print("BVR_FOREGROUND_RESULT " + json.dumps(report, default=str))
    bpy.ops.wm.quit_blender()
    return None

bpy.app.timers.register(verify, first_interval=1.0)
