"""Pure tracking-metre -> scene -> rig transforms with explicit provenance.

Viewer scale is intentionally absent: it must not alter performer measurements.
Native coordinate conventions and attachment alignment remain unqualified.
"""
from dataclasses import dataclass
import hashlib
import json
import math
from ..coordinates import Pose, compose, inverse
from .bindings import REQUIRED_ROLES


def assert_uniform_positive_scale(scale):
    values = tuple(scale)
    if len(values) != 3 or any(not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("Mirrored, zero or nonfinite rig scale is unsupported")
    if not math.isclose(values[0], values[1], rel_tol=1e-9, abs_tol=1e-12) or not math.isclose(values[1], values[2], rel_tol=1e-9, abs_tol=1e-12):
        raise ValueError("Nonuniform rig scale is unsupported")
    return values[0]


def scale_position(pose, factor):
    return Pose(tuple(v * factor for v in pose.position), pose.rotation)


@dataclass(frozen=True)
class CalibrationIdentity:
    binding_identity: str
    origin_identity: str
    rig_identity: str

    def __post_init__(self):
        if any(not isinstance(v, str) or not v for v in (self.binding_identity, self.origin_identity, self.rig_identity)):
            raise ValueError("Binding, origin and rig identities are required")


@dataclass(frozen=True)
class Calibration:
    identity: CalibrationIdentity
    tracking_to_scene: Pose
    rig_to_scene: Pose
    scene_units_per_meter: float
    rig_scale: tuple[float, float, float]
    attachment_offsets: tuple[tuple[str, Pose], ...] = ()
    floor_height_m: float = 0.0
    up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    forward: tuple[float, float, float] = (0.0, 1.0, 0.0)
    performer_dimensions_m: tuple[tuple[str, float], ...] = ()
    version: int = 1

    def __post_init__(self):
        if type(self.identity) is not CalibrationIdentity or type(self.tracking_to_scene) is not Pose or type(self.rig_to_scene) is not Pose:
            raise ValueError("Calibration requires immutable identity and core Pose transforms")
        if type(self.version) is not int or self.version != 1:
            raise ValueError("Unsupported calibration version")
        if not math.isfinite(self.scene_units_per_meter) or self.scene_units_per_meter <= 0:
            raise ValueError("Positive metric unit mapping required")
        assert_uniform_positive_scale(self.rig_scale)
        if not math.isfinite(self.floor_height_m):
            raise ValueError("Nonfinite floor height")
        for axis in (self.up, self.forward):
            if len(axis) != 3 or any(not math.isfinite(v) for v in axis) or not math.isclose(sum(v*v for v in axis), 1, abs_tol=1e-9):
                raise ValueError("Up and forward must be unit vectors")
        if not math.isclose(sum(a*b for a,b in zip(self.up, self.forward)), 0, abs_tol=1e-9):
            raise ValueError("Up and forward must be perpendicular")
        offsets = []
        for row in self.attachment_offsets:
            if type(row) not in (list, tuple) or len(row) != 2:
                raise ValueError("Attachment rows must contain role and Pose")
            role, pose = row
            if type(role) is not str or role not in REQUIRED_ROLES or type(pose) is not Pose:
                raise ValueError("Attachment requires a supported immutable role and core Pose")
            offsets.append((role, pose))
        offsets = tuple(offsets)
        if len({role for role, _ in offsets}) != len(offsets):
            raise ValueError("Duplicate attachment role")
        dimensions = []
        for row in self.performer_dimensions_m:
            if type(row) not in (list, tuple) or len(row) != 2:
                raise ValueError("Dimension rows must contain name and value")
            name, value = row
            if type(name) is not str or not name or type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("Dimensions require immutable names and finite positive values")
            dimensions.append((name, float(value)))
        dimensions = tuple(dimensions)
        if len({name for name, _ in dimensions}) != len(dimensions):
            raise ValueError("Duplicate performer dimensions")
        object.__setattr__(self, "attachment_offsets", offsets)
        object.__setattr__(self, "performer_dimensions_m", dimensions)
        object.__setattr__(self, "rig_scale", tuple(self.rig_scale))
        object.__setattr__(self, "up", tuple(self.up))
        object.__setattr__(self, "forward", tuple(self.forward))

    def assert_complete_attachments(self):
        if {role for role, _ in self.attachment_offsets} != set(REQUIRED_ROLES):
            raise ValueError("Full-body calibration requires all six explicit attachment offsets")

    def assert_current(self, identity):
        if identity != self.identity:
            raise ValueError("Bindings, tracking origin or rig changed; recalibration required")

    def tracking_pose_in_scene(self, tracking_pose_m):
        return compose(self.tracking_to_scene, scale_position(tracking_pose_m, self.scene_units_per_meter))

    def target_in_rig(self, role, tracking_pose_m, *, identity):
        self.assert_current(identity)
        if role not in REQUIRED_ROLES:
            raise ValueError("Unsupported target role")
        attachments = dict(self.attachment_offsets)
        if role not in attachments:
            raise ValueError("Requested role has no explicit attachment calibration")
        attachment = attachments[role]
        # Tracker attachment is in metres, so compose before the single conversion.
        scene_pose = self.tracking_pose_in_scene(compose(tracking_pose_m, attachment))
        rig_unscaled = compose(inverse(self.rig_to_scene), scene_pose)
        return scale_position(rig_unscaled, 1 / assert_uniform_positive_scale(self.rig_scale))

    def to_json(self):
        def pose_data(pose):
            return {"position": pose.position, "rotation": pose.rotation}
        data = {"version": self.version, "identity": {
            "binding_identity": self.identity.binding_identity, "origin_identity": self.identity.origin_identity,
            "rig_identity": self.identity.rig_identity},
            "tracking_to_scene": pose_data(self.tracking_to_scene), "rig_to_scene": pose_data(self.rig_to_scene),
            "scene_units_per_meter": self.scene_units_per_meter, "rig_scale": self.rig_scale,
            "attachment_offsets": {role: pose_data(pose) for role,pose in self.attachment_offsets},
            "floor_height_m": self.floor_height_m, "up": self.up, "forward": self.forward,
            "performer_dimensions_m": dict(self.performer_dimensions_m)}
        return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_json(cls, payload):
        data = json.loads(payload)
        allowed = {"version","identity","tracking_to_scene","rig_to_scene","scene_units_per_meter",
                   "rig_scale","attachment_offsets","floor_height_m","up","forward","performer_dimensions_m"}
        if not isinstance(data, dict) or set(data) != allowed:
            raise ValueError("Invalid calibration fields")
        def pose(row):
            if not isinstance(row, dict) or set(row) != {"position", "rotation"}:
                raise ValueError("Invalid pose fields")
            return Pose(tuple(row["position"]), tuple(row["rotation"]))
        return cls(CalibrationIdentity(**data["identity"]), pose(data["tracking_to_scene"]),
                   pose(data["rig_to_scene"]), data["scene_units_per_meter"], tuple(data["rig_scale"]),
                   tuple((role,pose(value)) for role,value in data["attachment_offsets"].items()),
                   data["floor_height_m"], tuple(data["up"]), tuple(data["forward"]),
                   tuple(data["performer_dimensions_m"].items()), data["version"])

    @property
    def fingerprint(self):
        return hashlib.sha256(self.to_json().encode()).hexdigest()


def neutral_attachment_offset(tracker_neutral_m, desired_target_neutral_m):
    """Attachment in tracker-local metres, including neutral orientation correction."""
    return compose(inverse(tracker_neutral_m), desired_target_neutral_m)
