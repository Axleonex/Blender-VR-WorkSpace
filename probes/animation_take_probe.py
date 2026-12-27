"""Unqualified foreground scratch Action/slot/NLA publication probe.

Run only in a factory-startup scratch instance. No run occurs on import.
"""
import uuid
import bpy
from bpy.props import StringProperty, BoolProperty

_target = None
_token = None
_used = set()


def make_action(obj, name, offset):
    action = bpy.data.actions.new(name)
    slot = action.slots.new("OBJECT", obj.name)
    layer = action.layers.new("BVR probe layer")
    strip = layer.strips.new(type="KEYFRAME")
    for frame in (1.0, 121.0):
        for i in range(3):
            assert strip.key_insert(slot, "location", i,
                                    offset + i + (frame - 1) / 120, frame)
    return action, slot


class BVRPROBE_OT_take(bpy.types.Operator):
    bl_idname = "bvr_probe.take"
    bl_label = "BVR Publish Scratch Take"
    bl_options = {"REGISTER", "UNDO"}
    token: StringProperty()
    inject_failure: BoolProperty(default=False)

    def execute(self, context):
        if bpy.app.background or self.token != _token or self.token in _used:
            return {"CANCELLED"}
        obj = context.scene.objects.get(_target)
        if obj is None or obj.type != "CAMERA":
            return {"CANCELLED"}
        _used.add(self.token)
        anim = obj.animation_data
        before_action, before_slot = anim.action, anim.action_slot
        owned_action = owned_track = None
        try:
            owned_action, slot = make_action(obj, "BVR New Take", 2)
            owned_track = anim.nla_tracks.new()
            owned_track.name = "BVR New Take"
            strip = owned_track.strips.new("BVR New Take", 1, owned_action)
            strip.action_slot = slot
            owned_track.mute = True  # Preserve earlier performance until explicit review.
            if self.inject_failure:
                raise RuntimeError("deliberate publication failure")
        except Exception:
            if owned_track is not None:
                anim.nla_tracks.remove(owned_track)
            anim.action = before_action
            anim.action_slot = before_slot
            if owned_action is not None:
                bpy.data.actions.remove(owned_action)
            return {"CANCELLED"}
        return {"FINISHED"}


def run_trial():
    global _target, _token
    if bpy.app.background or bpy.context.window is None:
        raise RuntimeError("Foreground undo context required")
    if not getattr(bpy.types, "BVRPROBE_OT_take", None):
        bpy.utils.register_class(BVRPROBE_OT_take)
    scene = bpy.data.scenes.new("BVR Animation Probe")
    camera = bpy.data.cameras.new("BVR Probe Camera")
    obj = bpy.data.objects.new("BVR Probe Camera", camera)
    scene.collection.objects.link(obj)
    bpy.context.window.scene = scene
    _target = obj.name
    anim = obj.animation_data_create()
    action, slot = make_action(obj, "BVR Existing Take", 0)
    anim.action, anim.action_slot = action, slot
    before_name, before_slot = action.name, slot.identifier
    before_tracks = tuple(t.name for t in anim.nla_tracks)
    _token = str(uuid.uuid4())
    bpy.ops.ed.undo_push(message="BVR animation baseline")
    assert bpy.ops.bvr_probe.take(token=_token) == {"FINISHED"}
    assert bpy.ops.bvr_probe.take(token=_token) == {"CANCELLED"}
    assert obj.animation_data.action.name == before_name
    assert bpy.ops.ed.undo() == {"FINISHED"}
    obj = bpy.context.scene.objects[_target]
    assert obj.animation_data.action.name == before_name
    assert obj.animation_data.action_slot.identifier == before_slot
    assert tuple(t.name for t in obj.animation_data.nla_tracks) == before_tracks
    _token = str(uuid.uuid4())
    assert bpy.ops.bvr_probe.take(token=_token, inject_failure=True) == {"CANCELLED"}
    assert obj.animation_data.action.name == before_name
    assert tuple(t.name for t in obj.animation_data.nla_tracks) == before_tracks
    print("BVR_ANIMATION_TRIAL_PASS", bpy.app.version_string,
          bpy.app.build_hash.decode())


def unregister():
    if getattr(bpy.types, "BVRPROBE_OT_take", None):
        bpy.utils.unregister_class(BVRPROBE_OT_take)
