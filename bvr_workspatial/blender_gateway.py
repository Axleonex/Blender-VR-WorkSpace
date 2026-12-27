"""Blender-native prepared transform transactions through one UNDO operator.

Preparing and cancelling do not write source data. Stable identities are Blender
ID.session_uid values; names are only used for scene membership lookups.
"""
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
import json
import math
from uuid import uuid4
import weakref

import bpy
from bpy.app.handlers import persistent
from bpy.props import StringProperty
from mathutils import Matrix, Vector, Quaternion

from .coordinates import Pose
from .interaction import CompletionRequest
from .scene_gateway import (
    PreparedManifest, PreparedTarget, SourceDescriptor, SceneGateway,
    admission_reason,
)

_prepared = {}
_MAX_PREPARED_MANIFESTS = 1024
_gateways = weakref.WeakSet()
_dispatch = {}
_registered = False


@dataclass(frozen=True)
class NativeCommitResult:
    status: str
    reason: str
    source_revision: str | None = None

    @property
    def applied(self):
        return self.status == "NATIVE_APPLIED"


def object_identity(obj):
    uid = int(obj.session_uid)
    if uid <= 0:
        raise ValueError("Blender did not expose a stable source session UID")
    return str(uid)


def object_pose(obj):
    position, rotation, _scale = obj.matrix_world.decompose()
    return Pose(tuple(position), tuple(rotation))


def _matrix_values(matrix):
    return tuple(float(v) for row in matrix for v in row)


def _curve_data(action, *, maximum_keys=50_000):
    curves = []
    count = 0
    if action is None:
        return curves
    for layer in action.layers:
        for strip in layer.strips:
            if strip.type != "KEYFRAME":
                continue
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    points = []
                    for key in curve.keyframe_points:
                        count += 1
                        if count > maximum_keys:
                            raise ValueError("Relevant animation exceeds admitted revision budget")
                        points.append((tuple(key.co), tuple(key.handle_left),
                                       tuple(key.handle_right), key.interpolation,
                                       key.handle_left_type, key.handle_right_type))
                    curves.append((bag.slot_handle, curve.data_path, curve.array_index,
                                   curve.extrapolation, bool(curve.mute), points))
    return curves


def source_revision(obj):
    """Bounded fingerprint of the transform, data, rig and animation being edited."""
    result = {
        "uid": object_identity(obj), "type": obj.type,
        "matrix": _matrix_values(obj.matrix_world),
        "rotation_mode": obj.rotation_mode,
        "parent": None if obj.parent is None else object_identity(obj.parent),
        "constraints": tuple((c.name, c.type, bool(c.mute), float(c.influence))
                             for c in obj.constraints),
        "linked": obj.library is not None, "override": obj.override_library is not None,
    }
    if obj.type == "MESH":
        if len(obj.data.vertices) > 10_000:
            raise ValueError("Mesh exceeds admitted source revision vertex budget")
        result["vertices"] = tuple(tuple(v.co) for v in obj.data.vertices)
    elif obj.type == "CAMERA":
        result["camera"] = (obj.data.type, obj.data.lens, obj.data.ortho_scale,
                            obj.data.clip_start, obj.data.clip_end, obj.data.shift_x,
                            obj.data.shift_y)
    elif obj.type == "ARMATURE":
        if len(obj.data.bones) > 256:
            raise ValueError("Rig exceeds admitted bone budget")
        result["rest"] = tuple((b.name, None if b.parent is None else b.parent.name,
                               _matrix_values(b.matrix_local)) for b in obj.data.bones)
        result["pose"] = tuple((b.name, _matrix_values(b.matrix_basis),
                               tuple((c.name, c.type, bool(c.mute), float(c.influence))
                                     for c in b.constraints)) for b in obj.pose.bones)
    anim = obj.animation_data
    if anim:
        if len(anim.nla_tracks) > 256 or sum(len(t.strips) for t in anim.nla_tracks) > 1024:
            raise ValueError("Animation exceeds admitted NLA revision budget")
        actions = {}
        def record(action):
            if action is None:
                return None
            uid = int(action.session_uid)
            if uid not in actions:
                actions[uid] = _curve_data(action)
            return uid
        result["animation"] = {
            "active": record(anim.action),
            "slot": None if anim.action_slot is None else anim.action_slot.identifier,
            "action_blend": anim.action_blend_type,
            "action_influence": anim.action_influence,
            "use_nla": anim.use_nla,
            "drivers": tuple((f.data_path, f.array_index, f.driver.type,
                              f.driver.expression) for f in anim.drivers),
            "tracks": tuple((t.name, bool(t.mute), bool(t.is_solo),
                             tuple((s.name, record(s.action),
                                    None if s.action_slot is None else s.action_slot.identifier,
                                    s.frame_start, s.frame_end, s.action_frame_start,
                                    s.action_frame_end, s.scale, s.repeat, s.blend_type,
                                    s.extrapolation, s.influence, bool(s.mute))
                                   for s in t.strips)) for t in anim.nla_tracks),
            "actions": actions,
        }
    payload = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def source_descriptor(obj):
    supported = obj.type in {"MESH", "EMPTY", "CAMERA"}
    heavy = (not supported or obj.parent is not None or bool(obj.modifiers) or
             (obj.animation_data is not None and bool(obj.animation_data.drivers)))
    return SourceDescriptor(
        object_identity(obj), source_revision(obj), object_pose(obj),
        kind="CAMERA" if obj.type == "CAMERA" else "OBJECT",
        editable=bool(obj.is_editable), linked=obj.library is not None or obj.override_library is not None,
        constrained=bool(obj.constraints), dependency_heavy=heavy,
    )


def prepare(context, objects, *, maximum_targets=64):
    if isinstance(maximum_targets, bool) or not isinstance(maximum_targets, int) or not 1 <= maximum_targets <= 4096:
        raise ValueError("Prepared target capacity must be between 1 and 4096")
    objects = tuple(islice(objects, maximum_targets + 1))
    if not objects or len(objects) > maximum_targets:
        raise ValueError("Prepared working set exceeds admission")
    # Flush pending RNA transforms before freezing source revision/proxies.
    # This evaluates dependencies; it does not edit source objects.
    context.view_layer.update()
    targets, bindings = [], {}
    for obj in objects:
        descriptor = source_descriptor(obj)
        reason = admission_reason(descriptor)
        if reason:
            raise ValueError(reason)
        if context.scene.objects.get(obj.name) != obj:
            raise ValueError("Target must belong to the current scene")
        points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
        # Empty/camera IDs have no mesh bounds; a small explicit selection proxy
        # provides eight cached corners without drawing or changing the source.
        if obj.type != "MESH":
            center = descriptor.pose.position
            bounds = tuple(v - .1 for v in center) + tuple(v + .1 for v in center)
        else:
            bounds = tuple(min(p[i] for p in points) for i in range(3)) + tuple(
                max(p[i] for p in points) for i in range(3))
        operations = ("Place", "Aim", "FreeGrab") if obj.type == "CAMERA" else ("Place", "FreeGrab")
        targets.append(PreparedTarget(descriptor, bounds, operations))
        bindings[descriptor.source_id] = obj
    manifest = PreparedManifest(tuple(targets), maximum_targets)
    if len(_prepared) >= _MAX_PREPARED_MANIFESTS:
        raise ValueError("Prepared manifest lifetime capacity reached")
    key = id(manifest)
    def release(reference, key=key):
        current = _prepared.get(key)
        if current is not None and current[0] is reference:
            _prepared.pop(key, None)
    _prepared[key] = (weakref.ref(manifest, release), bindings)
    return manifest


def _close_pose(a, b, tolerance=2e-5):
    position = max(abs(x - y) for x, y in zip(a.position, b.position)) <= tolerance
    orientation = abs(sum(x*y for x,y in zip(a.rotation,b.rotation))) >= 1 - tolerance
    return position and orientation


class BlenderSceneGateway(SceneGateway):
    """At-most-once intent authority with native Blender source revalidation."""
    def __init__(self, manifest):
        entry = _prepared.get(id(manifest))
        if entry is None or entry[0]() is not manifest:
            raise ValueError("Manifest requires a current native prepare() observation")
        self._objects = dict(entry[1])
        self._fail_next = False
        super().__init__(manifest, self._resolve)
        _gateways.add(self)

    def _resolve(self, uid):
        obj = self._objects.get(uid)
        if obj is None or object_identity(obj) != uid:
            return None
        return source_descriptor(obj)

    def authorize(self, request):
        return isinstance(request, CompletionRequest) and self.authorize_capture(request.token)

    def commit(self, request, *, fail_after_write=False):
        self._fail_next = bool(fail_after_write)
        return super().commit(request)

    def _validate(self, context, request):
        target = self.manifest.find(request.source_id)
        if target is None or request.operation not in target.operations:
            raise ValueError("Target/operation is outside the prepared working set")
        current = self._resolve(request.source_id)
        reason = admission_reason(current)
        if reason:
            raise ValueError(reason)
        obj = self._objects[request.source_id]
        if context.scene.objects.get(obj.name) != obj:
            raise ValueError("Prepared source is no longer in the current scene")
        if (current.source_id, current.revision, current.pose) != (
            target.source.source_id, target.source.revision, target.source.pose):
            raise ValueError("Prepared transform, geometry, animation or identity changed")
        if request.source_revision != current.revision or request.initial_pose != current.pose:
            raise ValueError("Captured transform/revision is stale")
        if not isinstance(request.preview_pose, Pose):
            raise ValueError("Finite immutable preview Pose required")
        if request.operation == "Place" and request.preview_pose.rotation != request.initial_pose.rotation:
            raise ValueError("Place must preserve captured orientation")
        if request.operation == "Aim" and request.preview_pose.position != request.initial_pose.position:
            raise ValueError("Aim must preserve captured camera position")
        return obj

    def _commit_consumed(self, request):
        if not _registered:
            return NativeCommitResult("REJECTED", "Native gateway operators are not registered")
        try:
            self._validate(bpy.context, request)
        except (ValueError, ReferenceError, RuntimeError) as error:
            return NativeCommitResult("REJECTED", str(error))
        nonce = uuid4().hex
        packet = {"gateway": self, "request": request, "failure": self._fail_next, "result": None}
        self._fail_next = False
        _dispatch[nonce] = packet
        try:
            result = bpy.ops.bvr_workspatial.apply_prepared_transform("EXEC_DEFAULT", True, transaction_id=nonce)
            if packet["result"] is None:
                return NativeCommitResult("REJECTED", "Native operator did not execute")
            return packet["result"]
        except Exception as error:
            return NativeCommitResult("REJECTED", "Native operator dispatch failed: " + str(error))
        finally:
            _dispatch.pop(nonce, None)

    def _transaction(self, context, request, fail_after_write):
        try:
            obj = self._validate(context, request)
        except Exception as error:
            return NativeCommitResult("REJECTED", str(error))
        before = obj.matrix_world.copy()
        before_revision = source_revision(obj)
        if _close_pose(object_pose(obj), request.preview_pose, tolerance=1e-9):
            return NativeCommitResult("NO_CHANGE", "Preview contains no source transform change", before_revision)
        try:
            _position, _rotation, scale = before.decompose()
            obj.matrix_world = Matrix.LocRotScale(Vector(request.preview_pose.position),
                                                 Quaternion(request.preview_pose.rotation), scale)
            context.view_layer.update()
            if fail_after_write:
                raise RuntimeError("Injected transform failure after source write")
            after = source_descriptor(obj)
            if admission_reason(after) or not _close_pose(after.pose, request.preview_pose):
                raise RuntimeError("Native transform failed numerical/source verification")
            return NativeCommitResult("NATIVE_APPLIED", "One registered Blender UNDO transaction", after.revision)
        except Exception as error:
            try:
                obj.matrix_world = before
                context.view_layer.update()
                if not _close_pose(object_pose(obj), request.initial_pose) or source_revision(obj) != before_revision:
                    raise RuntimeError("Source rollback did not restore the supported state")
                return NativeCommitResult("ROLLED_BACK", str(error))
            except Exception as restore_error:
                self.faulted = True
                return NativeCommitResult("FAULTED", "Rollback failed: " + str(restore_error))


class BVRWORKSPATIAL_OT_apply_prepared_transform(bpy.types.Operator):
    bl_idname = "bvr_workspatial.apply_prepared_transform"
    bl_label = "BVR Apply Prepared Transform"
    bl_options = {"REGISTER", "UNDO"}
    transaction_id: StringProperty(options={"HIDDEN"})

    def execute(self, context):
        packet = _dispatch.pop(self.transaction_id, None)
        if packet is None:
            return {"CANCELLED"}
        packet["result"] = packet["gateway"]._transaction(
            context, packet["request"], packet["failure"])
        return {"FINISHED"} if packet["result"].applied else {"CANCELLED"}


@persistent
def _invalidate_native_authority(*_args):
    _prepared.clear()
    _dispatch.clear()
    for gateway in tuple(_gateways):
        gateway._expected_token = None
        gateway.generation = (gateway.generation or 0) + 1
        gateway._objects.clear()


def register():
    global _registered
    if _registered:
        return
    bpy.utils.register_class(BVRWORKSPATIAL_OT_apply_prepared_transform)
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _invalidate_native_authority not in handlers:
            handlers.append(_invalidate_native_authority)
    _registered = True


def unregister():
    global _registered
    _invalidate_native_authority()
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _invalidate_native_authority in handlers:
            handlers.remove(_invalidate_native_authority)
    if _registered:
        bpy.utils.unregister_class(BVRWORKSPATIAL_OT_apply_prepared_transform)
    _registered = False

# Public coordinator names; identity remains ID.session_uid, never a name.
source_id = object_identity
describe = source_descriptor

def resolve(uid, context=None, *, maximum_objects=100_000):
    """Rebind a stable UID outside capture after Undo; names are not identities."""
    context = context or bpy.context
    if isinstance(maximum_objects, bool) or not isinstance(maximum_objects, int) or maximum_objects < 1:
        raise ValueError("Explicit scene inventory capacity required")
    if len(context.scene.objects) > maximum_objects:
        raise ValueError("Scene inventory exceeds rebind capacity")
    return next((obj for obj in context.scene.objects if object_identity(obj) == str(uid)), None)
