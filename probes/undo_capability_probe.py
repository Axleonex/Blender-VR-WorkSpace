"""Foreground scratch-only one-operation undo probe. Does not run on import."""
import time
import uuid
import bpy
from bpy.props import StringProperty, FloatVectorProperty, BoolProperty

_used = set()
_target = None
_revision = None
_token = None


def prepare():
    global _target, _revision, _token
    if bpy.app.background or bpy.context.window is None:
        raise RuntimeError("Foreground undo context required; no background PASS")
    scene = bpy.data.scenes.new("BVR Undo Probe")
    obj = bpy.data.objects.new("BVR Probe Prop", None)
    scene.collection.objects.link(obj)
    obj["bvr_probe_id"] = str(uuid.uuid4())
    bpy.context.window.scene = scene
    _target = obj.name
    _revision = tuple(v for row in obj.matrix_world for v in row)
    _token = str(uuid.uuid4())
    _used.clear()
    bpy.ops.ed.undo_push(message="BVR scratch baseline")
    return {"target": _target, "token": _token, "before": tuple(obj.location)}


class BVRPROBE_OT_transform(bpy.types.Operator):
    bl_idname = "bvr_probe.transform"
    bl_label = "BVR Probe Transform"
    bl_options = {"REGISTER", "UNDO"}

    token: StringProperty()
    target: StringProperty()
    location: FloatVectorProperty(size=3)
    inject_failure: BoolProperty(default=False)

    def execute(self, context):
        if bpy.app.background:
            return {"CANCELLED"}
        obj = context.scene.objects.get(self.target)
        if (self.token != _token or self.token in _used or obj is None
                or obj.name != _target or "bvr_probe_id" not in obj
                or tuple(v for row in obj.matrix_world for v in row) != _revision):
            return {"CANCELLED"}
        _used.add(self.token)
        before = obj.matrix_world.copy()
        started = time.perf_counter_ns()
        try:
            obj.location = self.location
            context.view_layer.update()
            if self.inject_failure:
                raise RuntimeError("deliberate bounded failure")
        except Exception:
            obj.matrix_world = before
            context.view_layer.update()
            return {"CANCELLED"}
        print("BVR_COMMIT_NS", time.perf_counter_ns() - started)
        return {"FINISHED"}


def run_trial():
    if not getattr(bpy.types, "BVRPROBE_OT_transform", None):
        bpy.utils.register_class(BVRPROBE_OT_transform)
    setup = prepare()
    result = bpy.ops.bvr_probe.transform(
        token=setup["token"], target=setup["target"], location=(1, 2, 3))
    assert result == {"FINISHED"}, result
    duplicate = bpy.ops.bvr_probe.transform(
        token=setup["token"], target=setup["target"], location=(4, 5, 6))
    assert duplicate == {"CANCELLED"}, duplicate
    assert tuple(bpy.context.scene.objects[setup["target"]].location) == (1, 2, 3)
    started = time.perf_counter_ns()
    result = bpy.ops.ed.undo()
    assert result == {"FINISHED"}, result
    obj = bpy.context.scene.objects.get(setup["target"])
    assert obj is not None and tuple(obj.location) == setup["before"]
    print("BVR_UNDO_NS", time.perf_counter_ns() - started)
    # Fresh isolated fixture: failed write restores and never claims success.
    setup = prepare()
    result = bpy.ops.bvr_probe.transform(
        token=setup["token"], target=setup["target"],
        location=(1, 2, 3), inject_failure=True)
    assert result == {"CANCELLED"} and tuple(
        bpy.context.scene.objects[setup["target"]].location) == setup["before"]
    print("BVR_UNDO_TRIAL_PASS", bpy.app.version_string, bpy.app.build_hash.decode())


def unregister():
    if getattr(bpy.types, "BVRPROBE_OT_transform", None):
        bpy.utils.unregister_class(BVRPROBE_OT_transform)
