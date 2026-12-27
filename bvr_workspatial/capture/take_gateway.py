"""Explicit non-immersive Blender Action/NLA take publication.

Raw input remains in a versioned JSON payload on the first owned Action.
Each channel/gap segment has an isolated Action and muted NLA strip, so no
animation curve connects samples across a gap. Existing animation stays linked.
"""
from dataclasses import dataclass
from itertools import islice
import math
import json
from uuid import UUID, uuid4

import bpy
from bpy.app.handlers import persistent
from bpy.props import StringProperty
from mathutils import Quaternion

from ..blender_gateway import object_identity, source_revision
from .schema import CaptureIdentity, ChannelKind, Take, Validity
from .resample import resample_take
from .passes import ReferencePassMerge, merge_reference_pass

_dispatch = {}
_used_tokens = set()
_registered = False


@dataclass(frozen=True)
class PublicationResult:
    status: str
    reason: str
    receipt: str | None = None
    action_names: tuple = ()
    track_names: tuple = ()

    @property
    def applied(self):
        return self.status == "APPLIED"


def _xr_running(context):
    state = getattr(context.window_manager, "xr_session_state", None)
    if state is None:
        return False
    # Public Blender API; inability to observe a session fails closed.
    try:
        return bool(state.is_running(context))
    except Exception:
        return True


def _target_admission(context, target):
    if target is None or target.type not in {"CAMERA", "MESH", "EMPTY", "ARMATURE"}:
        raise ValueError("Unsupported camera/object/rig target")
    if target.library is not None or target.override_library is not None or not target.is_editable:
        raise ValueError("Target must be editable local data")
    if context.scene.objects.get(target.name) != target:
        raise ValueError("Target must belong to the current scene")
    if target.animation_data and target.animation_data.drivers:
        raise ValueError("Driven target requires a separately qualified animation adapter")



def _source_revision(target):
    if target.type == "ARMATURE":
        from ..puppetry import rig_adapter
        contract = rig_adapter.admit_rig(target)
        revision = getattr(rig_adapter, "rig_source_revision", None)
        if revision is None:
            from ..tools.live_mocap import rig_source_revision
            revision = rig_source_revision
        return revision(target, contract)
    return source_revision(target)


def _normalized_mapping(target, take, mapping):
    channels = {c.channel_id: c for c in take.channels}
    if mapping is None:
        mapping = {c.channel_id: "" for c in take.channels if c.target_type in {"camera", "object"}}
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Explicit nonempty publication mapping required")
    if not set(mapping) <= set(channels):
        raise ValueError("Publication mapping names an absent channel")
    normalized = {}
    for cid, destination in mapping.items():
        channel = channels[cid]
        if channel.target_type == "tracker":
            raise ValueError("Raw tracker channels cannot be published as rig measurements")
        if destination in ("", None, "__OBJECT__"):
            if channel.target_type not in {"camera", "object"}:
                raise ValueError("Object mapping requires a camera/object channel")
            if target.type == "ARMATURE":
                raise ValueError("An armature requires explicit solved bone mappings")
            if target.parent is not None:
                raise ValueError("Parented object publication requires an explicit qualified local-space adapter")
            normalized[cid] = None
        else:
            if target.type != "ARMATURE" or not isinstance(destination, str):
                raise ValueError("Bone mapping requires an armature and bone name")
            if channel.kind != ChannelKind.SOLVED or channel.target_type not in {"bone", "rig-bone"}:
                raise ValueError("Bone publication requires solved local-basis channels")
            if destination not in target.pose.bones:
                raise ValueError("Mapped pose bone is missing")
            normalized[cid] = destination
    destinations = tuple(normalized.values())
    if len(set(destinations)) != len(destinations):
        raise ValueError("Multiple channels cannot overwrite one destination")
    return normalized


def _rotation_keys(subject, quaternion, previous_euler):
    rotation = Quaternion(quaternion)
    mode = subject.rotation_mode
    if mode == "QUATERNION":
        return "rotation_quaternion", tuple(rotation), None
    if mode == "AXIS_ANGLE":
        axis, angle = rotation.to_axis_angle()
        return "rotation_axis_angle", (angle, *tuple(axis)), None
    euler = rotation.to_euler(mode, previous_euler) if previous_euler is not None else rotation.to_euler(mode)
    return "rotation_euler", tuple(euler), euler


def _build_action(target, take, channel_id, segment, keys, destination, *, preserve_raw=False):
    name = "BVR " + take.take_id[:8] + " " + channel_id + " s" + str(segment)
    action = bpy.data.actions.new(name)
    try:
        slot = action.slots.new("OBJECT", target.name)
        layer = action.layers.new("BVR Recorded Take")
        key_strip = layer.strips.new(type="KEYFRAME")
        subject = target if destination is None else target.pose.bones[destination]
        position_path = "location" if destination is None else subject.path_from_id("location")
        previous_euler = None
        for key in keys:
            frame = float(key.frame)
            for index, value in enumerate(key.pose.position):
                if not key_strip.key_insert(slot, position_path, index, float(value), frame):
                    raise RuntimeError("Modern Action position insertion failed")
            rotation_path, values, previous_euler = _rotation_keys(subject, key.pose.rotation, previous_euler)
            if destination is not None:
                rotation_path = subject.path_from_id(rotation_path)
            for index, value in enumerate(values):
                if not key_strip.key_insert(slot, rotation_path, index, float(value), frame):
                    raise RuntimeError("Modern Action rotation insertion failed")
        for bag in key_strip.channelbags:
            for curve in bag.fcurves:
                for point in curve.keyframe_points:
                    point.interpolation = "LINEAR"
        action["bvr_take_id"] = take.take_id
        action["bvr_tracking_validity"] = "UNKNOWN" if any(key.validity == Validity.UNKNOWN for key in keys) else "recorded-per-observation"
        action["bvr_channel_id"] = channel_id
        action["bvr_segment_index"] = segment
        action["bvr_rotation_mode"] = subject.rotation_mode
        action["bvr_source_revision"] = take.identity.source_revision
        action["bvr_calibration_id"] = take.identity.calibration_id
        action["bvr_reference_frame"] = take.identity.reference_frame
        if preserve_raw:
            action["bvr_take_json"] = take.to_json()
        return action, slot
    except Exception:
        bpy.data.actions.remove(action)
        raise


def _validate_packet(context, packet):
    if _xr_running(context):
        raise ValueError("Exit the active XR session before resampling/baking/publication")
    target = packet["target"]
    _target_admission(context, target)
    if object_identity(target) != packet["target_uid"]:
        raise ValueError("Publication target identity changed")
    if _source_revision(target) != packet["expected_revision"]:
        raise ValueError("Relevant source/animation/rest state changed")
    if packet["current_identity"] != packet["take"].identity:
        raise ValueError("Capture identity is stale")
    _normalized_mapping(target, packet["take"], packet["mapping"])
    return target


def _publish_transaction(context, packet):
    try:
        target = _validate_packet(context, packet)
    except Exception as error:
        return PublicationResult("REJECTED", str(error))
    previous_anim = target.animation_data
    previous_action = None if previous_anim is None else previous_anim.action
    previous_slot = None if previous_anim is None else previous_anim.action_slot
    owned_actions, owned_tracks = [], []
    try:
        anim = target.animation_data_create()
        groups = {}
        for key in packet["keys"]:
            if key.channel_id in packet["mapping"]:
                groups.setdefault((key.channel_id, key.segment_index), []).append(key)
        if not groups:
            raise ValueError("No usable mapped observations")
        if len(groups) > 256:
            raise ValueError("Channel/segment publication budget exceeded")
        for (channel_id, segment), keys in sorted(groups.items()):
            keys = tuple(sorted(keys, key=lambda k: k.frame))
            action, slot = _build_action(
                target, packet["take"], channel_id, segment, keys,
                packet["mapping"][channel_id], preserve_raw=not owned_actions)
            action["bvr_take_id"] = packet["publication_id"]
            if not owned_actions and packet.get("reference_json") is not None:
                action["bvr_reference_pass_json"] = packet["reference_json"]
            owned_actions.append(action)
            track = anim.nla_tracks.new()
            owned_tracks.append(track)
            track.name = action.name
            track.mute = True
            start = float(keys[0].frame)
            end = float(keys[-1].frame)
            strip = track.strips.new(action.name, math.floor(start), action)
            strip.action_slot = slot
            strip.extrapolation = "NOTHING"
            strip.blend_type = "REPLACE"
            strip.frame_start = start
            strip.frame_end = max(end, start + 0.001)
            if packet["fail_after_create"]:
                raise RuntimeError("Injected animation publication failure")
        # Keep the original current Action, Action slot and all prior NLA data.
        if anim.action != previous_action or anim.action_slot != previous_slot:
            raise RuntimeError("Publication unexpectedly changed prior animation links")
        context.view_layer.update()
        return PublicationResult("APPLIED", "Separate editable muted NLA take published",
                                 uuid4().hex, tuple(a.name for a in owned_actions),
                                 tuple(t.name for t in owned_tracks))
    except Exception as error:
        try:
            anim = target.animation_data
            if anim is not None:
                for track in reversed(owned_tracks):
                    anim.nla_tracks.remove(track)
                anim.action = previous_action
                if previous_action is not None:
                    anim.action_slot = previous_slot
            for action in reversed(owned_actions):
                bpy.data.actions.remove(action)
            if previous_anim is None:
                target.animation_data_clear()
            context.view_layer.update()
            if _source_revision(target) != packet["expected_revision"]:
                raise RuntimeError("Animation rollback failed supported-state verification")
            return PublicationResult("ROLLED_BACK", str(error))
        except Exception as restore_error:
            return PublicationResult("FAULTED", "Animation restoration failed: " + str(restore_error))


def publish_take(context, target, take, *, mapping=None, expected_revision=None,
                 current_identity=None, max_output_samples=100_000,
                 fail_after_create=False, allow_unknown=False):
    """Publish reviewed capture data outside XR; this function never arms capture."""
    if not _registered:
        return PublicationResult("REJECTED", "Take gateway is not registered")
    if not isinstance(take, Take) or not isinstance(current_identity, CaptureIdentity):
        return PublicationResult("REJECTED", "Typed reviewed Take and current capture identity required")
    try:
        if _xr_running(context):
            raise ValueError("Exit the active XR session before baking/publication")
        if len(take.observations) > 100_000 or len(take.channels) > 256:
            raise ValueError("Raw take publication budget exceeded")
        if len(take.to_json().encode("utf-8")) > 16 * 1024 * 1024:
            raise ValueError("Raw take JSON publication budget exceeded")
        if current_identity != take.identity:
            raise ValueError("Capture identity changed")
        if not allow_unknown and any(row.validity == Validity.UNKNOWN for row in take.observations):
            raise ValueError("UNKNOWN tracking requires explicit limited/manual publication policy")
        _target_admission(context, target)
        normalized = _normalized_mapping(target, take, mapping)
        expected_revision = expected_revision or take.identity.source_revision
        if _source_revision(target) != expected_revision:
            raise ValueError("Relevant source/animation revision changed")
        if take.take_id in _used_tokens or any(
            action.get("bvr_take_id") == take.take_id for action in bpy.data.actions):
            return PublicationResult("REJECTED", "Take token already consumed or published")
        if len(_used_tokens) >= 1024:
            raise ValueError("Publication intent capacity reached; new session required")
        keys = resample_take(take, max_output_samples=max_output_samples)
        if not keys:
            raise ValueError("No usable observations to publish")
        _used_tokens.add(take.take_id)
        nonce = uuid4().hex
        packet = {
            "target": target, "target_uid": object_identity(target), "take": take,
            "publication_id": take.take_id, "reference_json": None,
            "mapping": normalized, "keys": keys, "current_identity": current_identity,
            "expected_revision": expected_revision, "fail_after_create": bool(fail_after_create),
            "allow_unknown": bool(allow_unknown), "result": None,
        }
        _dispatch[nonce] = packet
        try:
            bpy.ops.bvr_workspatial.publish_recorded_take("EXEC_DEFAULT", True, transaction_id=nonce)
            return packet["result"] or PublicationResult("REJECTED", "Publication operator did not execute")
        finally:
            _dispatch.pop(nonce, None)
    except Exception as error:
        return PublicationResult("REJECTED", str(error))



def publish_reference_pass(context, target, composite, *, mapping=None,
                           expected_revision=None, current_identity=None,
                           allow_unknown=False, max_output_samples=100_000,
                           fail_after_create=False):
    """Publish compatible merged timeline keys without rewriting raw clocks."""
    if not _registered or not isinstance(composite, ReferencePassMerge):
        return PublicationResult("REJECTED", "Registered gateway and immutable ReferencePassMerge required")
    try:
        UUID(composite.merge_id)
        if _xr_running(context):
            raise ValueError("Exit the active XR session before reference-pass publication")
        rebuilt = merge_reference_pass(
            composite.reference_take, composite.replacement_take,
            composite.selected_channel_ids,
            reference_compatibility=composite.compatibility,
            replacement_compatibility=composite.compatibility,
            max_output_samples=max_output_samples)
        if rebuilt.keys != composite.keys:
            raise ValueError("Reference-pass keys do not match retained raw sources")
        take = composite.reference_take
        if not isinstance(current_identity, CaptureIdentity) or current_identity != take.identity:
            raise ValueError("Reference-pass capture identity changed")
        _target_admission(context, target)
        normalized = _normalized_mapping(target, take, mapping)
        expected_revision = expected_revision or take.identity.source_revision
        if _source_revision(target) != expected_revision:
            raise ValueError("Reference-pass source/animation revision changed")
        if not allow_unknown and any(key.validity == Validity.UNKNOWN for key in composite.keys):
            raise ValueError("UNKNOWN keys require explicit limited/manual publication policy")
        if composite.merge_id in _used_tokens or any(
            action.get("bvr_take_id") == composite.merge_id for action in bpy.data.actions):
            return PublicationResult("REJECTED", "Reference-pass token already consumed or published")
        if len(_used_tokens) >= 1024:
            raise ValueError("Publication intent capacity reached; new session required")
        metadata = {
            "schema_version": 1, "merge_id": composite.merge_id,
            "reference_take": composite.reference_take.to_dict(),
            "replacement_take": composite.replacement_take.to_dict(),
            "selected_channel_ids": composite.selected_channel_ids,
            "compatibility": {
                "rig_id": composite.compatibility.rig_id,
                "rest_pose_id": composite.compatibility.rest_pose_id,
                "role_mapping_id": composite.compatibility.role_mapping_id,
                "solver_profile_id": composite.compatibility.solver_profile_id,
            },
        }
        reference_json = json.dumps(metadata, separators=(",", ":"), allow_nan=False)
        if len(reference_json.encode("utf-8")) > 32 * 1024 * 1024:
            raise ValueError("Reference-pass raw source payload budget exceeded")
        _used_tokens.add(composite.merge_id)
        nonce = uuid4().hex
        packet = {
            "target": target, "target_uid": object_identity(target), "take": take,
            "publication_id": composite.merge_id, "reference_json": reference_json,
            "mapping": normalized, "keys": composite.keys,
            "current_identity": current_identity, "expected_revision": expected_revision,
            "fail_after_create": bool(fail_after_create), "allow_unknown": bool(allow_unknown),
            "result": None,
        }
        _dispatch[nonce] = packet
        try:
            bpy.ops.bvr_workspatial.publish_recorded_take("EXEC_DEFAULT", True, transaction_id=nonce)
            return packet["result"] or PublicationResult("REJECTED", "Reference-pass operator did not execute")
        finally:
            _dispatch.pop(nonce, None)
    except Exception as error:
        return PublicationResult("REJECTED", str(error))


def publish_snapshot(context, target, take, **kwargs):
    if not isinstance(take, Take) or ("capture_kind", "pose_snapshot") not in take.filters:
        return PublicationResult("REJECTED", "Reviewed pose snapshot Take required")
    return publish_take(context, target, take, **kwargs)


class BVRWORKSPATIAL_OT_publish_recorded_take(bpy.types.Operator):
    bl_idname = "bvr_workspatial.publish_recorded_take"
    bl_label = "BVR Apply Recorded Take"
    bl_options = {"REGISTER", "UNDO"}
    transaction_id: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        packet = _dispatch.pop(self.transaction_id, None)
        if packet is None:
            return {"CANCELLED"}
        packet["result"] = _publish_transaction(context, packet)
        return {"FINISHED"} if packet["result"].applied else {"CANCELLED"}


@persistent
def _clear_loaded_intents(*_args):
    _dispatch.clear()
    _used_tokens.clear()


def register():
    global _registered
    if _registered:
        return
    bpy.utils.register_class(BVRWORKSPATIAL_OT_publish_recorded_take)
    if _clear_loaded_intents not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_clear_loaded_intents)
    _registered = True


def unregister():
    global _registered
    _clear_loaded_intents()
    if _clear_loaded_intents in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_clear_loaded_intents)
    if _registered:
        bpy.utils.unregister_class(BVRWORKSPATIAL_OT_publish_recorded_take)
    _registered = False
