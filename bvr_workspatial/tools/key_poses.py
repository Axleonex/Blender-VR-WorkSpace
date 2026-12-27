"""Publish authored poses without pretending they are live measurements."""
from ..coordinates import Pose


def pair(first, last):
    if not isinstance(first, Pose) or not isinstance(last, Pose):
        raise ValueError("Set both poses before Apply")
    if sum(x*y for x, y in zip(first.rotation, last.rotation)) < 0:
        last = Pose(last.position, tuple(-n for n in last.rotation))
    return ((1, first), (25, last))


def publish(obj, poses, fail=False):
    import bpy
    from ..capture.take_gateway import _rotation_keys
    keys = pair(*poses)
    old = obj.animation_data
    old_action = old.action if old else None
    old_slot = old.action_slot if old else None
    action = bpy.data.actions.new("BVR Two Poses - " + obj.name)
    track = None
    try:
        slot = action.slots.new("OBJECT", obj.name)
        strip = action.layers.new("BVR Poses").strips.new(type="KEYFRAME")
        euler = None
        for frame, pose in keys:
            path, rotation, euler = _rotation_keys(obj, pose.rotation, euler)
            for channel, values in (("location", pose.position), (path, rotation)):
                for index, value in enumerate(values):
                    if not strip.key_insert(slot, channel, index, value, float(frame)):
                        raise RuntimeError("Pose insertion failed")
        for bag in strip.channelbags:
            for curve in bag.fcurves:
                for point in curve.keyframe_points:
                    point.interpolation = 'LINEAR'
        anim = obj.animation_data_create()
        track = anim.nla_tracks.new()
        track.name = action.name
        track.mute = True
        take = track.strips.new(action.name, 1, action)
        take.action_slot = slot
        if fail or anim.action != old_action or anim.action_slot != old_slot:
            raise RuntimeError("Could not preserve earlier action and slot")
    except Exception:
        if track is not None:
            obj.animation_data.nla_tracks.remove(track)
        if old is None:
            obj.animation_data_clear()
        bpy.data.actions.remove(action)
        raise
