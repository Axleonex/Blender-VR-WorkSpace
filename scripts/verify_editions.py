"""Isolated Blender test of actual adapters, synthetic animation and file input only."""
from pathlib import Path
import json
import sys
import time
import traceback
import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE = ROOT / "docs/evidence/software/tmp"
BASE.mkdir(parents=True,exist_ok=True)
BVH = """HIERARCHY
ROOT Hips
{
 OFFSET 0 0 0
 CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
 JOINT Spine
 {
  OFFSET 0 1 0
  CHANNELS 3 Zrotation Xrotation Yrotation
  End Site
  {
   OFFSET 0 1 0
  }
 }
}
MOTION
Frames: 2
Frame Time: 0.04166667
0 0 0 0 0 0 0 0 0
1 2 3 0 0 10 0 20 0
"""


def run(context,mod):
    report = {}
    settings = context.window_manager.bvr_integrations
    assert settings.core_only
    def perform(tool,expected="FINISHED",**kwargs):
        before = set(bpy.data.objects.keys())
        start = time.perf_counter_ns()
        result = bpy.ops.bvr.integrate("EXEC_DEFAULT",True,tool=tool,**kwargs)
        elapsed = (time.perf_counter_ns()-start)/1e6
        assert result == {expected},(tool,result)
        after = set(bpy.data.objects.keys())
        if expected=="CANCELLED":
            assert after == before
            return
        report[tool+"_ms"] = elapsed
        assert len(after-before)==1 and before <= after
        return bpy.data.objects[(after-before).pop()]

    obj = context.active_object
    assert obj.type=="MESH"
    obj.data.vertices[0].co.x += .55
    coords = [tuple(v.co) for v in obj.data.vertices]
    from types import SimpleNamespace
    from unittest.mock import patch
    from bvr_workspatial.integrations import availability, BY_KEY
    settings.circle = True
    perform("circle","CANCELLED")
    settings.core_only = False
    perform("flatten","CANCELLED")
    for key in mod.integrations.BY_KEY:
        setattr(settings,key,True)
    # Host adapter decisions under missing dependency, conflict and high redraw frequency.
    from bvr_workspatial import app
    fake = SimpleNamespace(window_manager=context.window_manager, active_object=obj, mode="OBJECT",
                           preferences=SimpleNamespace(addons={}))
    assert "BVH importer" in availability(fake,BY_KEY["bvh"])
    fake.preferences.addons["bl_ext.local.tracking_toolkit"] = True
    assert "tracking_toolkit" in availability(fake,BY_KEY["circle"])
    with patch.object(app,"_INSTANCE",SimpleNamespace(xr=True)):
        perform("circle","CANCELLED")
    with patch.object(mod.integrations,"_vendor_error","Missing module"):
        perform("circle","CANCELLED")
        assert not availability(context,BY_KEY["bvh"])
    times = []
    for _ in range(201):
        t = time.perf_counter_ns()
        for spec in BY_KEY.values():
            availability(context,spec)
        times.append((time.perf_counter_ns()-t)/1e6)
    report["availability_ms_p50_p95"] = [sorted(times)[i] for i in (100,190)]
    assert report["availability_ms_p50_p95"][1] < 10
    assert bpy.ops.bvr.prepare()=={"FINISHED"}
    assert bpy.ops.bvr.command(command="EXTRUDE")=={"FINISHED"}
    perform("circle","CANCELLED")
    assert bpy.ops.bvr.command(command="CANCEL")=={"FINISHED"}
    perform("circle","CANCELLED",face=999)
    report["guards"] = ["core_only","disabled","pending_edit","invalid_face","known_owner",
                         "missing_importer","simulated_xr","vendor_failure"]
    if not bpy.app.background:
        bpy.ops.ed.undo_push(message="Before Extended")
    patch = perform("flatten",radius=4)
    assert patch.data != obj.data and [tuple(v.co) for v in patch.data.vertices]!=coords
    if not bpy.app.background:
        name = patch.name
        assert bpy.ops.ed.undo()=={"FINISHED"} and name not in bpy.data.objects
        obj = context.active_object
        settings = context.window_manager.bvr_integrations
        assert [tuple(v.co) for v in obj.data.vertices]==coords
        report["undo"] = True
    face = next(p.index for p in obj.data.polygons if 0 in p.vertices)
    rounded = perform("circle",face=face)
    assert [tuple(v.co) for v in rounded.data.vertices]!=coords
    assert [tuple(v.co) for v in obj.data.vertices]==coords
    from bvr_workspatial.geometry_gateway import _cue
    _cue(context,SimpleNamespace(points=[(0,0,0),(.5,.001,0),(1,0,0),(1,1,0)],
         frame=context.scene.frame_current,target=obj),False)
    cue = bpy.data.objects["BVR Cue"]
    context.view_layer.objects.active = cue
    simplified = perform("cue")
    def count(o):
        return len(o.data.layers.active.current_frame().drawing.strokes[0].points)
    assert count(cue)==4 and count(simplified)==3
    empty = bpy.data.objects.new("Synthetic Tracker",None)
    context.scene.collection.objects.link(empty)
    context.view_layer.objects.active = empty
    perform("tracker","CANCELLED")
    empty.rotation_mode = "QUATERNION"
    for frame in (1,12,24):
        empty.location = (frame,frame*2,3)
        empty.rotation_quaternion = (1,0,0,0)
        for path in ("location","rotation_quaternion"):
            empty.keyframe_insert(data_path=path,frame=frame)
    original = empty.animation_data.action
    original_camera = context.scene.camera
    camera = perform("tracker")
    assert camera.type=="CAMERA" and camera.animation_data.action!=original
    assert empty.animation_data.action==original and context.scene.camera==original_camera
    context.scene.frame_set(12)
    assert tuple(camera.location)==(12,24,3)
    path = BASE/"test.bvh"
    path.write_text(BVH.replace("Frames: 2","Frames: 3"))
    perform("bvh","CANCELLED",filepath=str(path))
    path.write_text(BVH)
    selection = set(context.selected_objects)
    rig = perform("bvh",filepath=str(path))
    assert rig.type=="ARMATURE" and len(rig.data.bones)==2 and rig.animation_data.action
    assert context.scene.frame_current==12 and context.active_object==empty
    assert set(context.selected_objects)==selection
    report["guards"] += ["no_recording","bad_bvh"]
    from bvr_workspatial.integrations import actions
    original_call = actions.mesh_copy
    context.view_layer.objects.active = obj
    previous = len(bpy.data.meshes)
    def fail(*args):
        original_call(*args)
        unrelated = bpy.data.objects.new("Independent handler",None)
        context.scene.collection.objects.link(unrelated)
        raise RuntimeError("Injected rollback")
    try:
        actions.mesh_copy = fail
        assert bpy.ops.bvr.integrate(tool="flatten",radius=4)=={"CANCELLED"}
        assert bpy.data.objects.get("Independent handler")
        assert len([o for o in bpy.data.objects if o.name.startswith("BVR Flatten")]) == int(bpy.app.background)
    finally:
        actions.mesh_copy = original_call
    assert len(bpy.data.meshes)==previous
    report["rollback"] = True
    settings.core_only = True
    perform("bvh","CANCELLED",filepath=str(path))
    assert bpy.ops.bvr.prepare()=={"FINISHED"}
    if not bpy.app.background:
        names = [o.name for o in (rounded, simplified, camera, rig, empty)]
        path = BASE/"integrations.blend"
        bpy.ops.wm.save_as_mainfile(filepath=str(path))
        bpy.ops.wm.open_mainfile(filepath=str(path))
        assert all(n in bpy.data.objects for n in names)
        assert bpy.data.objects[names[2]].animation_data.action != bpy.data.objects[names[-1]].animation_data.action
        assert count(bpy.data.objects[names[1]])==3
        report["reopen"] = True
    return report


def verify():
    import bvr_workspatial as mod
    report = {"version":bpy.app.version_string,"background":bpy.app.background,"hardware_tested":False}
    try:
        mod.register()
        assert not mod.integration_error,mod.integration_error
        if bpy.app.background:
            report.update(run(bpy.context,mod))
        else:
            win = bpy.context.window_manager.windows[0]
            area = next(a for a in win.screen.areas if a.type=="VIEW_3D")
            region = next(r for r in area.regions if r.type=="WINDOW")
            with bpy.context.temp_override(window=win,area=area,region=region):
                report.update(run(bpy.context,mod))
        mod.unregister()
        assert not hasattr(bpy.types.WindowManager,"bvr_integrations")
        report["passed"] = True
    except Exception:
        report.update(passed=False,error=traceback.format_exc())
    output = BASE.parent / ("adapters-bg.json" if bpy.app.background else "adapters-fg.json")
    output.write_text(json.dumps(report,indent=2))
    print(report,flush=True)
    if not bpy.app.background:
        bpy.ops.wm.quit_blender()
    elif not report["passed"]:
        raise RuntimeError(report["error"])


if bpy.app.background:
    verify()
else:
    bpy.app.timers.register(verify,first_interval=1)
