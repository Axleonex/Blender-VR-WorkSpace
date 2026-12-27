"""Provisional state authority. Emits immutable requests; performs no scene writes."""
from dataclasses import dataclass, replace
from enum import Enum
from uuid import uuid4
from .coordinates import Pose

class State(str, Enum):
    IDLE = "Idle"
    HOVER = "Hover"
    CAPTURED = "Captured"
    SUSPENDED = "Suspended"

@dataclass(frozen=True)
class CaptureToken:
    session: str
    generation: int
    sequence: int

@dataclass(frozen=True)
class Capture:
    token: CaptureToken
    source_id: str
    source_revision: str
    operation: str
    initial_pose: Pose
    preview_pose: Pose

@dataclass(frozen=True)
class CompletionRequest:
    token: CaptureToken
    source_id: str
    source_revision: str
    operation: str
    initial_pose: Pose
    preview_pose: Pose

@dataclass(frozen=True)
class Snapshot:
    state: State
    generation: int
    capture: Capture | None = None
    hover_id: str | None = None
    reason: str | None = None
    activation_ready: bool = False

class Interaction:
    """Single-threaded coordinator; asynchronous adapters carry generation/token."""
    def __init__(self, session=None):
        if session is not None and (not isinstance(session,str) or not session):
            raise ValueError("Immutable nonempty session identity required")
        self.session = session or uuid4().hex
        self._sequence = 0
        self._snapshot = Snapshot(State.IDLE,0)

    @property
    def snapshot(self):
        return self._snapshot

    def released(self, generation):
        if generation != self.snapshot.generation or self.snapshot.state == State.CAPTURED:
            return False
        self._snapshot = replace(self.snapshot,activation_ready=True)
        return True

    def hover(self, source_id, generation):
        if source_id is not None and (not isinstance(source_id,str) or not source_id):
            raise ValueError("Immutable hover source identity required")
        if generation != self.snapshot.generation or self.snapshot.state in (State.CAPTURED, State.SUSPENDED):
            return False
        self._snapshot = replace(self.snapshot,state=State.HOVER if source_id else State.IDLE,hover_id=source_id)
        return True

    def activate(self, source_id, source_revision, operation, initial_pose, generation):
        s = self.snapshot
        if generation != s.generation or not s.activation_ready or s.state not in (State.IDLE,State.HOVER):
            return None
        if not all(isinstance(x,str) and x for x in (source_id,source_revision,operation)) or operation not in ("Place","Aim","FreeGrab"):
            raise ValueError("Explicit source, revision and admitted operation required")
        if not isinstance(initial_pose,Pose):
            raise TypeError("Expected immutable Pose")
        self._sequence += 1
        token = CaptureToken(self.session,s.generation,self._sequence)
        c = Capture(token,source_id,source_revision,operation,initial_pose,initial_pose)
        self._snapshot = Snapshot(State.CAPTURED,s.generation,c)
        return token

    def preview(self, token, pose):
        c = self.snapshot.capture
        if c is None or c.token != token:
            return False
        if not isinstance(pose,Pose):
            raise TypeError("Expected immutable Pose")
        self._snapshot = replace(self.snapshot,capture=replace(c,preview_pose=pose))
        return True

    def complete(self, token):
        c = self.snapshot.capture
        if self.snapshot.state != State.CAPTURED or c is None or token != c.token:
            return None
        request = CompletionRequest(c.token,c.source_id,c.source_revision,c.operation,c.initial_pose,c.preview_pose)
        # Consume before dispatch; retry/duplicate callbacks cannot emit again.
        self._snapshot = Snapshot(State.IDLE,self.snapshot.generation,activation_ready=False)
        return request

    def cancel(self, token):
        c = self.snapshot.capture
        if c is None or token != c.token:
            return False
        self._snapshot = Snapshot(State.IDLE,self.snapshot.generation,reason="Cancelled")
        return True

    def invalidate(self, reason, suspended=True):
        if not isinstance(reason,str) or not reason:
            raise ValueError("Explicit immutable interruption reason required")
        self._snapshot = Snapshot(State.SUSPENDED if suspended else State.IDLE,
                                  self.snapshot.generation+1,reason=reason)
        return self.snapshot.generation

    def resume_session(self):
        # Does not recover intent: adapter must observe released, then activated.
        if self.snapshot.state != State.SUSPENDED:
            return False
        self._snapshot = Snapshot(State.IDLE,self.snapshot.generation)
        return True
