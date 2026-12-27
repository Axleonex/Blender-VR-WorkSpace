"""Provisional, Blender-independent immutable capture schema.

Observation timestamps come from one monotonic host clock. Hardware timestamps
have their own declared clock and are never used to order or resample a take.
"""
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from itertools import islice
import json
import math
from uuid import UUID

SCHEMA_VERSION = 1


def _integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")



def _bounded_tuple(iterable, maximum, name):
    """Consume at most maximum+1 items, including an endless input iterator."""
    _integer(maximum, name + " cap", 1)
    values = tuple(islice(iterable, maximum + 1))
    if len(values) > maximum:
        raise ValueError(name + " exceeds admission cap")
    return values


def _label(value, name, optional=False, maximum=1024):
    if not isinstance(value, str) or (not optional and not value) or len(value) > maximum:
        raise ValueError(f"{name} must be bounded text")


def _fraction(value):
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("nonfinite fraction")
        return Fraction(str(value))
    return Fraction(value)


class Validity(str, Enum):
    VALID = "valid"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class ChannelKind(str, Enum):
    RAW = "raw"
    SOLVED = "solved"


@dataclass(frozen=True)
class Pose:
    position: tuple
    rotation: tuple  # quaternion w, x, y, z

    def __post_init__(self):
        position = tuple(float(v) for v in self.position)
        rotation = tuple(float(v) for v in self.rotation)
        if len(position) != 3 or len(rotation) != 4:
            raise ValueError("Pose requires xyz position and wxyz quaternion")
        if not all(math.isfinite(v) for v in position + rotation):
            raise ValueError("nonfinite pose")
        norm = math.sqrt(sum(v * v for v in rotation))
        if abs(norm - 1.0) > 1e-5:
            raise ValueError("quaternion must be normalized")
        object.__setattr__(self, "position", position)
        object.__setattr__(self, "rotation", rotation)


@dataclass(frozen=True)
class FrameRate:
    fps: int = 24
    fps_base: Fraction = Fraction(1)

    def __post_init__(self):
        _integer(self.fps, "fps", 1)
        base = _fraction(self.fps_base)
        if base <= 0:
            raise ValueError("fps_base must be positive")
        object.__setattr__(self, "fps_base", base)

    @property
    def frames_per_second(self):
        return Fraction(self.fps) / self.fps_base

    @property
    def period_ns(self):
        return Fraction(1_000_000_000) / self.frames_per_second


@dataclass(frozen=True)
class CaptureIdentity:
    source_revision: str
    session_generation: int
    origin_generation: int
    runtime_identity: str
    calibration_id: str
    reference_frame: str

    def __post_init__(self):
        for name in ("source_revision", "runtime_identity", "calibration_id", "reference_frame"):
            _label(getattr(self, name), name)
        _integer(self.session_generation, "session_generation")
        _integer(self.origin_generation, "origin_generation")


@dataclass(frozen=True)
class Channel:
    channel_id: str
    kind: ChannelKind = ChannelKind.RAW
    target_type: str = "camera"
    units: str = "metres"
    axes: str = "right-handed,+X-right,+Y-forward,+Z-up"
    reference_frame: str = "capture-origin"
    calibration_id: str = "uncalibrated"
    provenance: str = "native-observation"

    def __post_init__(self):
        object.__setattr__(self, "kind", ChannelKind(self.kind))
        for name in ("channel_id", "target_type", "units", "axes", "reference_frame",
                     "calibration_id", "provenance"):
            _label(getattr(self, name), name)


@dataclass(frozen=True)
class Observation:
    channel_id: str
    observation_time_ns: int
    pose: Pose
    validity: Validity = Validity.UNKNOWN
    confidence: float | None = None
    validity_provenance: str = "not-exposed"
    hardware_time_ns: int | None = None
    hardware_clock_id: str | None = None

    def __post_init__(self):
        _label(self.channel_id, "channel_id")
        _integer(self.observation_time_ns, "observation_time_ns")
        if not isinstance(self.pose, Pose):
            raise ValueError("observation requires a Pose")
        object.__setattr__(self, "validity", Validity(self.validity))
        _label(self.validity_provenance, "validity_provenance")
        if self.confidence is not None:
            if not math.isfinite(self.confidence) or not 0 <= self.confidence <= 1:
                raise ValueError("confidence must be finite in [0, 1]")
        if self.hardware_time_ns is not None:
            _integer(self.hardware_time_ns, "hardware_time_ns")
            _label(self.hardware_clock_id, "hardware_clock_id")
        elif self.hardware_clock_id is not None:
            raise ValueError("hardware clock without hardware timestamp")


@dataclass(frozen=True)
class Gap:
    start_time_ns: int
    end_time_ns: int | None
    reason: str
    channel_ids: tuple = ()  # empty means all channels

    def __post_init__(self):
        _integer(self.start_time_ns, "gap start")
        if self.end_time_ns is not None:
            _integer(self.end_time_ns, "gap end")
            if self.end_time_ns < self.start_time_ns:
                raise ValueError("gap end precedes start")
        _label(self.reason, "gap reason")
        object.__setattr__(self, "channel_ids", tuple(self.channel_ids))
        if len(set(self.channel_ids)) != len(self.channel_ids):
            raise ValueError("duplicate gap channels")
        for cid in self.channel_ids:
            _label(cid, "gap channel")


def observation_dict(observation):
    return {
        "channel_id": observation.channel_id,
        "observation_time_ns": observation.observation_time_ns,
        "pose": {"position": observation.pose.position, "rotation": observation.pose.rotation},
        "validity": observation.validity.value,
        "confidence": observation.confidence,
        "validity_provenance": observation.validity_provenance,
        "hardware_time_ns": observation.hardware_time_ns,
        "hardware_clock_id": observation.hardware_clock_id,
    }


def observation_payload_bytes(observation):
    return len(json.dumps(observation_dict(observation), separators=(",", ":"),
                          allow_nan=False).encode("utf-8"))


@dataclass(frozen=True)
class Take:
    take_id: str
    identity: CaptureIdentity
    channels: tuple
    started_at_ns: int
    frame_rate: FrameRate = field(default_factory=FrameRate)
    starting_frame: Fraction = Fraction(1)
    observations: tuple = ()
    gaps: tuple = ()
    filters: tuple = ()  # immutable (setting name, serialized value) pairs
    wall_clock_description: str = ""
    stop_reason: str = ""
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        UUID(self.take_id)
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError("unsupported take schema version")
        if not isinstance(self.identity, CaptureIdentity) or not isinstance(self.frame_rate, FrameRate):
            raise ValueError("typed identity and frame_rate required")
        _integer(self.started_at_ns, "started_at_ns")
        object.__setattr__(self, "starting_frame", _fraction(self.starting_frame))
        for name in ("channels", "observations", "gaps"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        object.__setattr__(self, "filters", tuple(tuple(item) for item in self.filters))
        _label(self.wall_clock_description, "wall_clock_description", optional=True)
        _label(self.stop_reason, "stop_reason", optional=True)
        if not self.channels or any(not isinstance(c, Channel) for c in self.channels):
            raise ValueError("take requires typed channels")
        channel_ids = {c.channel_id for c in self.channels}
        if len(channel_ids) != len(self.channels):
            raise ValueError("duplicate channel identity")
        for c in self.channels:
            if c.reference_frame != self.identity.reference_frame or c.calibration_id != self.identity.calibration_id:
                raise ValueError("channel frame/calibration does not match take")
        previous = {}
        previous_global = self.started_at_ns
        for o in self.observations:
            if not isinstance(o, Observation) or o.channel_id not in channel_ids:
                raise ValueError("unknown or untyped observation channel")
            if o.observation_time_ns < previous_global:
                raise ValueError("nonmonotonic global observation order")
            if o.observation_time_ns <= previous.get(o.channel_id, -1):
                raise ValueError("duplicate or nonmonotonic channel observation")
            previous[o.channel_id] = o.observation_time_ns
            previous_global = o.observation_time_ns
        for gap in self.gaps:
            if not isinstance(gap, Gap) or not set(gap.channel_ids) <= channel_ids:
                raise ValueError("unknown or untyped gap channels")
            if gap.start_time_ns < self.started_at_ns:
                raise ValueError("gap precedes recording")
        for setting in self.filters:
            if len(setting) != 2:
                raise ValueError("filter requires name/value pair")
            _label(setting[0], "filter name")
            _label(setting[1], "filter value", optional=True, maximum=65536)

    def to_dict(self):
        i = self.identity
        return {
            "schema_version": self.schema_version, "take_id": self.take_id,
            "identity": {
                "source_revision": i.source_revision, "session_generation": i.session_generation,
                "origin_generation": i.origin_generation, "runtime_identity": i.runtime_identity,
                "calibration_id": i.calibration_id, "reference_frame": i.reference_frame,
            },
            "channels": [{
                "channel_id": c.channel_id, "kind": c.kind.value, "target_type": c.target_type,
                "units": c.units, "axes": c.axes, "reference_frame": c.reference_frame,
                "calibration_id": c.calibration_id, "provenance": c.provenance,
            } for c in self.channels],
            "started_at_ns": self.started_at_ns,
            "frame_rate": {"fps": self.frame_rate.fps, "fps_base": {
                "numerator": self.frame_rate.fps_base.numerator,
                "denominator": self.frame_rate.fps_base.denominator}},
            "starting_frame": {"numerator": self.starting_frame.numerator,
                               "denominator": self.starting_frame.denominator},
            "observations": [observation_dict(o) for o in self.observations],
            "gaps": [{"start_time_ns": g.start_time_ns, "end_time_ns": g.end_time_ns,
                      "reason": g.reason, "channel_ids": g.channel_ids} for g in self.gaps],
            "filters": self.filters, "wall_clock_description": self.wall_clock_description,
            "stop_reason": self.stop_reason,
        }

    def to_json(self):
        return json.dumps(self.to_dict(), separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_dict(cls, data):
        rate = data["frame_rate"]
        base = rate["fps_base"]
        frame = data["starting_frame"]
        observations = []
        for row in data["observations"]:
            row = dict(row)
            row["pose"] = Pose(**row["pose"])
            observations.append(Observation(**row))
        return cls(
            schema_version=data["schema_version"], take_id=data["take_id"],
            identity=CaptureIdentity(**data["identity"]),
            channels=tuple(Channel(**c) for c in data["channels"]),
            started_at_ns=data["started_at_ns"],
            frame_rate=FrameRate(rate["fps"], Fraction(base["numerator"], base["denominator"])),
            starting_frame=Fraction(frame["numerator"], frame["denominator"]),
            observations=tuple(observations), gaps=tuple(Gap(**g) for g in data["gaps"]),
            filters=tuple(tuple(item) for item in data["filters"]),
            wall_clock_description=data["wall_clock_description"], stop_reason=data["stop_reason"],
        )

    @classmethod
    def from_json(cls, payload, *, max_bytes=64 * 1024 * 1024):
        _integer(max_bytes, "max_bytes", 1)
        if not isinstance(payload, str) or len(payload.encode("utf-8")) > max_bytes:
            raise ValueError("take JSON exceeds admitted payload size")
        def reject_constant(value):
            raise ValueError(f"nonfinite JSON constant: {value}")
        return cls.from_dict(json.loads(payload, parse_constant=reject_constant))
