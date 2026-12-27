"""Neutral controller attachment and explicit parent/rest-pose control mapping."""
from dataclasses import dataclass
from ..coordinates import Pose, compose, inverse
from ..mocap.calibration import assert_uniform_positive_scale, scale_position


@dataclass(frozen=True)
class MappingIdentity:
    session_identity: str
    origin_identity: str
    rig_identity: str
    profile_identity: str

    def __post_init__(self):
        if any(not isinstance(v, str) or not v for v in (
                self.session_identity, self.origin_identity, self.rig_identity, self.profile_identity)):
            raise ValueError("Explicit mapping identity is required")


@dataclass(frozen=True)
class TargetMapping:
    identity: MappingIdentity
    observed_role: str
    control_identity: str
    neutral_offset: Pose
    parent_to_world: Pose
    parent_scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    rest_local: Pose = Pose()

    def __post_init__(self):
        if type(self.identity) is not MappingIdentity:
            raise ValueError("Immutable MappingIdentity required")
        if type(self.observed_role) is not str or not self.observed_role or type(self.control_identity) is not str or not self.control_identity:
            raise ValueError("Observed role and control identity must be immutable strings")
        if any(type(pose) is not Pose for pose in (self.neutral_offset, self.parent_to_world, self.rest_local)):
            raise ValueError("Mapping transforms must be core Pose instances")
        assert_uniform_positive_scale(self.parent_scale)
        object.__setattr__(self, "parent_scale", tuple(self.parent_scale))

    @classmethod
    def capture(cls, identity, observed_role, control_identity, controller_neutral_world,
                control_neutral_world, parent_to_world, parent_scale=(1.0,1.0,1.0), rest_local=Pose()):
        if type(controller_neutral_world) is not Pose or type(control_neutral_world) is not Pose:
            raise ValueError("Neutral controller and control transforms must be core Pose instances")
        return cls(identity, observed_role, control_identity,
                   compose(inverse(controller_neutral_world), control_neutral_world),
                   parent_to_world, parent_scale, rest_local)

    def target_local(self, controller_world, *, identity, observed=True):
        if identity != self.identity:
            raise ValueError("Mapping identity changed; recapture neutral mapping")
        if not observed:
            raise ValueError("Missing observations cannot be mapped as measurements")
        world = compose(controller_world, self.neutral_offset)
        unscaled_local = compose(inverse(self.parent_to_world), world)
        return scale_position(unscaled_local, 1/assert_uniform_positive_scale(self.parent_scale))

    def rest_delta(self, controller_world, *, identity, observed=True):
        target = self.target_local(controller_world, identity=identity, observed=observed)
        return compose(inverse(self.rest_local), target)
