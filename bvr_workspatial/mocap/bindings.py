"""Versioned persistent role bindings. Transient enumeration is never identity."""
from dataclasses import dataclass
import hashlib
import json
from itertools import islice

REQUIRED_ROLES = ("head", "left_hand", "right_hand", "waist", "left_foot", "right_foot")
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Binding:
    semantic_role: str
    physical_id: str | None
    runtime_role: str
    user_confirmed: bool = False

    def __post_init__(self):
        if self.semantic_role not in REQUIRED_ROLES:
            raise ValueError("Unsupported semantic role")
        if not isinstance(self.runtime_role, str) or not self.runtime_role:
            raise ValueError("A named runtime role is required")
        if self.physical_id is not None and (not isinstance(self.physical_id, str) or not self.physical_id):
            raise ValueError("Physical identity must be a stable string or None")
        if type(self.user_confirmed) is not bool:
            raise ValueError("user_confirmed must be boolean")


@dataclass(frozen=True)
class BindingProfile:
    profile_id: str
    bindings: tuple[Binding, ...]
    version: int = SCHEMA_VERSION

    def __post_init__(self):
        rows = tuple(islice(iter(self.bindings), len(REQUIRED_ROLES) + 1))
        if len(rows) > len(REQUIRED_ROLES) or any(type(row) is not Binding for row in rows):
            raise ValueError("Profiles require at most six immutable Binding rows")
        object.__setattr__(self, "bindings", rows)
        if not isinstance(self.profile_id, str) or not self.profile_id:
            raise ValueError("A profile identity is required")
        if type(self.version) is not int or self.version != SCHEMA_VERSION:
            raise ValueError("Unsupported binding schema")
        roles = [b.semantic_role for b in self.bindings]
        stable_ids = [b.physical_id for b in self.bindings if b.physical_id is not None]
        if len(roles) != len(set(roles)) or len(stable_ids) != len(set(stable_ids)):
            raise ValueError("Duplicate semantic or physical identity")
        runtime_roles = [b.runtime_role for b in self.bindings]
        if len(runtime_roles) != len(set(runtime_roles)):
            raise ValueError("Duplicate runtime role")

    def assert_complete(self):
        if set(b.semantic_role for b in self.bindings) != set(REQUIRED_ROLES):
            raise ValueError("All six required roles must be bound")

    def to_json(self):
        # Never serialize observation handles, indices, or confirmation session IDs.
        data = {"version": self.version, "profile_id": self.profile_id, "bindings": [
            {"semantic_role": b.semantic_role, "physical_id": b.physical_id,
             "runtime_role": b.runtime_role, "user_confirmed": b.user_confirmed}
            for b in sorted(self.bindings, key=lambda b: b.semantic_role)]}
        return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_json(cls, payload):
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {"version", "profile_id", "bindings"}:
            raise ValueError("Invalid binding profile fields")
        if type(data["version"]) is not int or data["version"] != SCHEMA_VERSION:
            raise ValueError("Unsupported binding schema")
        if not isinstance(data["bindings"], list):
            raise ValueError("Bindings must be an array")
        values = []
        for row in data["bindings"]:
            if not isinstance(row, dict) or set(row) != {"semantic_role", "physical_id", "runtime_role", "user_confirmed"}:
                raise ValueError("Invalid binding fields")
            values.append(Binding(**row))
        return cls(data["profile_id"], tuple(values), data["version"])

    @property
    def fingerprint(self):
        return hashlib.sha256(self.to_json().encode("utf-8")).hexdigest()
