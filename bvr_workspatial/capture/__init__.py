"""Provisional pure capture contracts, independent of Blender and XR."""
from .schema import (
    SCHEMA_VERSION, CaptureIdentity, Channel, ChannelKind, FrameRate, Gap,
    Observation, Pose, Take, Validity,
)
from .recorder import CaptureLimits, Recorder, RecorderState, StaleTakeToken
from .resample import ResampledSample, resample_take

__all__ = [
    "SCHEMA_VERSION", "CaptureIdentity", "Channel", "ChannelKind", "FrameRate",
    "Gap", "Observation", "Pose", "Take", "Validity", "CaptureLimits",
    "Recorder", "RecorderState", "StaleTakeToken", "ResampledSample", "resample_take",
]

from .passes import PassCompatibility, ReferencePassMerge, merge_reference_pass
from .snapshot import SnapshotObservation, PoseSnapshotter, snapshot_take

__all__ += [
    "PassCompatibility", "ReferencePassMerge", "merge_reference_pass",
    "SnapshotObservation", "PoseSnapshotter", "snapshot_take",
]
