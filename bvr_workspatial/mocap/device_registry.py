"""Role resolution and capture authority independent of any native XR API.

Observation handles are transient runtime handles, not array indices. Native
capabilities must establish what physical IDs, validity and timestamps mean.
"""
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
from itertools import islice
from .bindings import BindingProfile, REQUIRED_ROLES

MAX_OBSERVATIONS = 64


class Validity(str, Enum):
    VALID = "VALID"
    LOST = "LOST"
    UNKNOWN = "UNKNOWN"


class RoleStatus(str, Enum):
    MEASURED = "MEASURED"
    UNKNOWN = "UNKNOWN"
    ABSENT = "ABSENT"


class CaptureState(str, Enum):
    IDLE = "IDLE"
    ARMED = "ARMED"
    SUSPENDED = "SUSPENDED"


@dataclass(frozen=True)
class DeviceObservation:
    observation_key: str
    runtime_role: str
    session_generation: int
    physical_id: str | None = None
    validity: Validity = Validity.UNKNOWN
    has_pose: bool = False
    capabilities: frozenset[str] = frozenset()
    observed_at: float | None = None
    sample_time: float | None = None

    def __post_init__(self):
        if not isinstance(self.observation_key, str) or not self.observation_key or not isinstance(self.runtime_role, str) or not self.runtime_role:
            raise ValueError("Named transient handle and runtime role required")
        if type(self.session_generation) is not int or self.session_generation < 0:
            raise ValueError("Invalid session generation")
        if self.physical_id is not None and (not isinstance(self.physical_id, str) or not self.physical_id):
            raise ValueError("Invalid physical ID")
        object.__setattr__(self, "validity", Validity(self.validity))
        object.__setattr__(self, "capabilities", frozenset(self.capabilities))
        if type(self.has_pose) is not bool:
            raise ValueError("has_pose must be boolean")
        for value in (self.observed_at, self.sample_time):
            if value is not None and not math.isfinite(value):
                raise ValueError("Nonfinite timestamp")


@dataclass(frozen=True)
class ResolvedRole:
    semantic_role: str
    observation: DeviceObservation | None
    confirmed: bool

    @property
    def status(self):
        if self.observation is None or self.observation.validity is Validity.LOST:
            return RoleStatus.ABSENT
        if not self.confirmed or not self.observation.has_pose or self.observation.validity is Validity.UNKNOWN:
            return RoleStatus.UNKNOWN
        return RoleStatus.MEASURED


class DeviceRegistry:
    def __init__(self, profile: BindingProfile):
        if type(profile) is not BindingProfile:
            raise ValueError("Registry requires an immutable BindingProfile")
        self.profile = profile
        self.session_generation = None
        self.revision = 0
        self.roles = {}
        self.capture_state = CaptureState.IDLE
        self.suspension_reason = None
        self._unknown_confirmations = {}
        self._signature = None
        self._activation_held = False
        self._allow_unknown = False

    def set_profile(self, profile):
        if type(profile) is not BindingProfile:
            raise ValueError("Registry requires an immutable BindingProfile")
        if profile.fingerprint != self.profile.fingerprint:
            self.profile = profile
            self._unknown_confirmations.clear()
            self.roles.clear()
            self._signature = None
            self.revision += 1
            self.invalidate("binding profile changed")

    def invalidate(self, reason):
        self.capture_state = CaptureState.SUSPENDED
        self.suspension_reason = reason
        # A release must be observed after interruption; reconnect cannot restart.
        self._activation_held = True

    def update(self, observations, session_generation):
        observations = tuple(islice(iter(observations), MAX_OBSERVATIONS + 1))
        if len(observations) > MAX_OBSERVATIONS or any(type(row) is not DeviceObservation for row in observations):
            self.roles.clear()
            self.revision += 1
            self.invalidate("invalid or oversized observation snapshot")
            raise ValueError("Snapshot requires at most 64 immutable DeviceObservation rows")
        if type(session_generation) is not int or session_generation < 0:
            raise ValueError("Invalid session generation")
        if self.session_generation is not None and session_generation < self.session_generation:
            raise ValueError("Stale session snapshot")
        if any(o.session_generation != session_generation for o in observations):
            self.roles.clear()
            self.revision += 1
            self.invalidate("mixed-session snapshot")
            raise ValueError("Mixed-session snapshot")
        keys = [o.observation_key for o in observations]
        stable = [o.physical_id for o in observations if o.physical_id is not None]
        runtime_roles = [o.runtime_role for o in observations]
        if len(keys) != len(set(keys)) or len(stable) != len(set(stable)) or len(runtime_roles) != len(set(runtime_roles)):
            self.roles.clear()
            self.revision += 1
            self.invalidate("ambiguous device snapshot")
            raise ValueError("Duplicate observation, physical identity or runtime role")
        session_changed = self.session_generation is not None and session_generation != self.session_generation
        if session_changed:
            self._unknown_confirmations.clear()
        self.session_generation = session_generation
        resolved = {}
        for binding in self.profile.bindings:
            matches = [o for o in observations if o.runtime_role == binding.runtime_role and
                       (binding.physical_id is None or o.physical_id == binding.physical_id)]
            observation = matches[0] if len(matches) == 1 else None
            confirmed = binding.user_confirmed
            if binding.physical_id is None:
                expected = (session_generation, observation.observation_key) if observation else None
                confirmed = expected is not None and self._unknown_confirmations.get(binding.semantic_role) == expected
                if observation is not None and observation.validity is Validity.LOST:
                    confirmed = False
                if not confirmed and binding.semantic_role in self._unknown_confirmations:
                    self.revision += 1
                if not confirmed:
                    self._unknown_confirmations.pop(binding.semantic_role, None)
            resolved[binding.semantic_role] = ResolvedRole(binding.semantic_role, observation, confirmed)
        signature = tuple((role, resolved.get(role).observation.physical_id if resolved.get(role) and resolved[role].observation else None,
                           resolved[role].observation.observation_key if resolved.get(role) and resolved[role].observation and
                           resolved[role].observation.physical_id is None else None,
                           resolved[role].observation.runtime_role if resolved.get(role) and resolved[role].observation else None)
                          for role in REQUIRED_ROLES)
        changed = self._signature is not None and signature != self._signature
        if self._signature is None or changed or session_changed:
            self.revision += 1
        self._signature = signature
        self.roles = resolved
        if changed or session_changed:
            self.invalidate("binding identity or session changed")
        elif self.capture_state is CaptureState.ARMED and not self.can_arm(self._allow_unknown):
            self.invalidate("required role unavailable or validity unknown")
        return dict(self.roles)

    def confirm_unknown(self, semantic_role, observation_key, session_generation):
        role = self.roles.get(semantic_role)
        binding = next((b for b in self.profile.bindings if b.semantic_role == semantic_role), None)
        if binding is None or binding.physical_id is not None or role is None or role.observation is None:
            raise ValueError("Role does not require transient identity confirmation")
        o = role.observation
        if o.observation_key != observation_key or o.session_generation != session_generation:
            raise ValueError("Confirmation is stale")
        self._unknown_confirmations[semantic_role] = (session_generation, observation_key)
        self.roles[semantic_role] = ResolvedRole(semantic_role, o, True)
        self.revision += 1
        self.invalidate("identity explicitly confirmed; calibration required")

    @property
    def binding_identity(self):
        payload = (self.profile.fingerprint, self.session_generation, self.revision, self._signature)
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def can_arm(self, allow_manual_unknown=False):
        try:
            self.profile.assert_complete()
        except ValueError:
            return False
        for role in REQUIRED_ROLES:
            resolved = self.roles.get(role)
            if resolved is None or not resolved.confirmed or resolved.observation is None:
                return False
            o = resolved.observation
            if not o.has_pose or o.validity is Validity.LOST:
                return False
            if o.validity is Validity.UNKNOWN and not allow_manual_unknown:
                return False
        return True

    def arm(self, *, calibration_valid, calibration_binding_identity, activation_pressed, allow_manual_unknown=False):
        if not activation_pressed:
            self._activation_held = False
            return False
        if self._activation_held:
            return False
        self._activation_held = True
        if not calibration_valid or calibration_binding_identity != self.binding_identity or not self.can_arm(allow_manual_unknown):
            return False
        self._allow_unknown = bool(allow_manual_unknown)
        self.capture_state = CaptureState.ARMED
        self.suspension_reason = None
        return True

    @property
    def validity_limit(self):
        if any(r.observation is not None and r.observation.validity is Validity.UNKNOWN for r in self.roles.values()):
            return "UNKNOWN per-device validity; manual-stop limitation must remain visible"
        return None
