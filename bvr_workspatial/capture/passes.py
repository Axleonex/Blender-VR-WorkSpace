"""Immutable review artifact for compatible reference-animation passes.

Raw source takes are retained verbatim. Output keys share timeline frames;
their observation timestamps retain each original capture clock reading.
"""
from dataclasses import dataclass
from uuid import uuid4

from .schema import Take, _label
from .resample import resample_take


@dataclass(frozen=True)
class PassCompatibility:
    rig_id: str
    rest_pose_id: str
    role_mapping_id: str
    solver_profile_id: str

    def __post_init__(self):
        for name in ("rig_id", "rest_pose_id", "role_mapping_id", "solver_profile_id"):
            _label(getattr(self, name), name)


@dataclass(frozen=True)
class ReferencePassMerge:
    merge_id: str
    reference_take: Take
    replacement_take: Take
    selected_channel_ids: tuple
    compatibility: PassCompatibility
    keys: tuple

    @property
    def channels(self):
        return self.reference_take.channels

    @property
    def source_take_ids(self):
        return self.reference_take.take_id, self.replacement_take.take_id


def merge_reference_pass(reference_take, replacement_take, selected_channel_ids, *,
                         reference_compatibility, replacement_compatibility,
                         max_output_samples=1_000_000):
    if not isinstance(reference_take, Take) or not isinstance(replacement_take, Take):
        raise ValueError("typed source takes required")
    if (not isinstance(reference_compatibility, PassCompatibility) or
        reference_compatibility != replacement_compatibility):
        raise ValueError("rig/rest pose/role map/solver compatibility mismatch")
    if reference_take.identity != replacement_take.identity:
        raise ValueError("source/session/origin/runtime/calibration/reference mismatch")
    if (reference_take.frame_rate != replacement_take.frame_rate or
        reference_take.starting_frame != replacement_take.starting_frame):
        raise ValueError("rational rate or timeline starting frame mismatch")
    if reference_take.filters != replacement_take.filters:
        raise ValueError("filter settings mismatch; per-channel filter provenance is not supported")
    selected = tuple(selected_channel_ids)
    if not selected or len(set(selected)) != len(selected):
        raise ValueError("select distinct channels explicitly")
    primary = {c.channel_id: c for c in reference_take.channels}
    replacement = {c.channel_id: c for c in replacement_take.channels}
    if not set(selected) <= primary.keys() or not set(selected) <= replacement.keys():
        raise ValueError("unavailable selected channel")
    for cid in selected:
        if primary[cid] != replacement[cid]:
            raise ValueError("selected channel metadata or raw/solved kind mismatch")
        if not any(o.channel_id == cid for o in replacement_take.observations):
            raise ValueError("replacement selected channel has no observations")
    base_keys = resample_take(reference_take, max_output_samples=max_output_samples)
    pass_keys = resample_take(replacement_take, max_output_samples=max_output_samples)
    # Whole-channel replacement: unselected reference channels remain intact.
    # There is no hidden range blending or hold-last across a shorter pass.
    keys = tuple(sorted(
        tuple(k for k in base_keys if k.channel_id not in selected) +
        tuple(k for k in pass_keys if k.channel_id in selected),
        key=lambda k: (k.frame, k.channel_id)))
    if len(keys) > max_output_samples:
        raise ValueError("merged output exceeds admitted sample cap")
    if any(not any(k.channel_id == cid for k in keys) for cid in selected):
        raise ValueError("replacement selected channel has no usable output")
    return ReferencePassMerge(str(uuid4()), reference_take, replacement_take,
                              selected, reference_compatibility, keys)
