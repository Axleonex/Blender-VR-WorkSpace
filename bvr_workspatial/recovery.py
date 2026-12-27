"""One explicit parked preview slot; no draft persistence or implicit overwrite."""
from dataclasses import dataclass
from .coordinates import Pose
from .tools.stage import capture_grab
from .interaction import Capture

@dataclass(frozen=True)
class ParkedPreview:
    name: str
    source_id: str
    source_revision: str
    operation: str
    initial_pose: Pose
    preview_pose: Pose
    origin_id: str
    profile_id: str
    session: str
    generation: int

@dataclass(frozen=True)
class ResumePreview:
    draft: ParkedPreview
    grab_reference: object

class ParkedSlot:
    def __init__(self):
        self.preview = None

    def park(self, name, capture, origin_id, profile_id):
        if self.preview is not None:
            raise ValueError("Discard the existing parked preview before replacement")
        if not all(isinstance(x,str) and x for x in (name,origin_id,profile_id)) or not isinstance(capture,Capture):
            raise ValueError("Named capture with explicit origin/profile required")
        self.preview = ParkedPreview(name,capture.source_id,capture.source_revision,capture.operation,
            capture.initial_pose,capture.preview_pose,origin_id,profile_id,capture.token.session,capture.token.generation)
        return self.preview

    def prepare_resume(self, source_id, source_revision, origin_id, profile_id, hand_pose, source_admitted=True):
        p = self.preview
        if p is None:
            raise ValueError("No parked preview")
        if not source_admitted or (source_id,source_revision)!=(p.source_id,p.source_revision):
            raise ValueError("Parked source is deleted, unsupported or stale")
        if (origin_id,profile_id)!=(p.origin_id,p.profile_id):
            raise ValueError("Origin/profile changed; verified rebasing is unavailable")
        # Caller still obtains a fresh Interaction token after released then activated.
        return ResumePreview(p,capture_grab(p.preview_pose,hand_pose))

    def discard(self):
        existed = self.preview is not None
        self.preview = None
        return existed

    def file_loaded(self):
        self.discard()
