"""Scene application is distinct from confirmed save of the current revision."""
from dataclasses import dataclass
from enum import Enum
from uuid import uuid4

class PersistenceStatus(str,Enum):
    UNSAVED = "Unsaved"
    APPLIED = "Applied to scene"
    SAVED = "Saved to file"

@dataclass(frozen=True)
class SaveTicket:
    identity: str
    revision: str
    file_path: str

@dataclass(frozen=True)
class PersistenceSnapshot:
    revision: str
    applied_revision: str | None = None
    saved_revision: str | None = None
    file_path: str | None = None
    blender_dirty: bool = True

    @property
    def status(self):
        if self.file_path and self.saved_revision==self.revision and not self.blender_dirty:
            return PersistenceStatus.SAVED
        if self.applied_revision==self.revision:
            return PersistenceStatus.APPLIED
        return PersistenceStatus.UNSAVED

class Persistence:
    def __init__(self, revision):
        if not isinstance(revision,str) or not revision:
            raise ValueError("Explicit relevant source revision required")
        self.snapshot = PersistenceSnapshot(revision)
        self._save_ticket = None

    def source_changed(self, revision, applied=False, blender_dirty=True):
        if not isinstance(revision,str) or not revision:
            raise ValueError("Explicit source revision required")
        s = self.snapshot
        self.snapshot = PersistenceSnapshot(revision,revision if applied else None,s.saved_revision,s.file_path,bool(blender_dirty))
        # Save already in flight may complete, but cannot confirm newer revision.

    def begin_save(self, file_path, immersive=False):
        if immersive:
            raise ValueError("Saving requires the non-immersive boundary")
        if not file_path:
            raise ValueError("Untitled files cannot be confirmed saved")
        if self._save_ticket is not None:
            raise ValueError("Save already pending")
        self._save_ticket = SaveTicket(uuid4().hex,self.snapshot.revision,str(file_path))
        return self._save_ticket

    def finish_save(self, ticket, success, blender_dirty):
        if ticket != self._save_ticket or ticket is None:
            return False
        self._save_ticket = None
        s = self.snapshot
        if not success:
            return False
        if ticket.revision != s.revision or blender_dirty:
            return False
        self.snapshot = PersistenceSnapshot(s.revision,s.applied_revision,s.revision,ticket.file_path,False)
        return True

    def observe_blender_dirty(self, dirty):
        s = self.snapshot
        self.snapshot = PersistenceSnapshot(s.revision,s.applied_revision,s.saved_revision,s.file_path,bool(dirty))

    def file_loaded(self, revision, file_path, blender_dirty):
        if not isinstance(revision,str) or not revision:
            raise ValueError("Explicit loaded revision required")
        self._save_ticket = None
        saved = revision if file_path and not blender_dirty else None
        self.snapshot = PersistenceSnapshot(revision,None,saved,file_path,bool(blender_dirty))
