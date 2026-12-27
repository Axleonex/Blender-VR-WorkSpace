"""PROVISIONAL pure admission and dispatch. Native Blender binding is UNQUALIFIED.

Injected SOFTWARE_TEST callbacks verify contract logic only; they cannot establish
Blender operator/context/undo behavior. No bpy import or native mutation exists.
"""
from dataclasses import dataclass
from enum import Enum
from .coordinates import Pose, finite_vector
from .interaction import CaptureToken, CompletionRequest

class Binding(str,Enum):
    UNQUALIFIED = "UNQUALIFIED"
    SOFTWARE_TEST = "SOFTWARE_TEST"

@dataclass(frozen=True)
class SourceDescriptor:
    source_id: str
    revision: str
    pose: Pose
    kind: str = "OBJECT"
    identity_kind: str = "stable_uid"
    editable: bool = True
    linked: bool = False
    constrained: bool = False
    dependency_heavy: bool = False

def admission_reason(source):
    if not isinstance(source,SourceDescriptor):
        return "Source deleted or descriptor unavailable"
    if not isinstance(source.source_id,str) or not source.source_id or source.identity_kind!="stable_uid":
        return "Stable immutable source UID required; object names are not identities"
    if not isinstance(source.revision,str) or not source.revision:
        return "Relevant source revision required"
    if not isinstance(source.pose,Pose):
        return "Finite immutable rigid pose required"
    if source.kind not in ("OBJECT","CAMERA"):
        return "Unsupported target kind"
    if not source.editable:
        return "Source is not editable"
    if source.linked:
        return "Linked source is not admitted"
    if source.constrained:
        return "Constrained source is not admitted"
    if source.dependency_heavy:
        return "Dependency-heavy source is not admitted"
    return None

@dataclass(frozen=True)
class PreparedTarget:
    source: SourceDescriptor
    proxy_bounds: tuple
    operations: tuple

    def __post_init__(self):
        reason=admission_reason(self.source)
        if reason:
            raise ValueError(reason)
        bounds=finite_vector(self.proxy_bounds,6)
        if any(bounds[i]>bounds[i+3] for i in range(3)):
            raise ValueError("Invalid prepared proxy bounds")
        operations=tuple(self.operations)
        admitted=("Place","Aim","FreeGrab") if self.source.kind=="CAMERA" else ("Place","FreeGrab")
        if not operations or len(operations)>3 or len(set(operations))!=len(operations) or any(x not in admitted for x in operations):
            raise ValueError("Unsupported prepared operation")
        object.__setattr__(self,"proxy_bounds",bounds)
        object.__setattr__(self,"operations",operations)

@dataclass(frozen=True)
class PreparedManifest:
    targets: tuple
    maximum_targets: int

    def __post_init__(self):
        targets=tuple(self.targets)
        if not isinstance(self.maximum_targets,int) or not 1<=self.maximum_targets<=4096:
            raise ValueError("Explicit manifest bound 1-4096 required")
        if not targets or len(targets)>self.maximum_targets:
            raise ValueError("Prepared working set outside declared bound")
        if not all(isinstance(x,PreparedTarget) for x in targets):
            raise TypeError("Prepared targets required")
        ids=[x.source.source_id for x in targets]
        if len(ids)!=len(set(ids)):
            raise ValueError("Duplicate stable source identity")
        object.__setattr__(self,"targets",targets)

    def find(self,source_id):
        return next((x for x in self.targets if x.source.source_id==source_id),None)

@dataclass(frozen=True)
class CommitResult:
    status: str
    reason: str
    source_revision: str | None = None

    @property
    def applied(self):
        return self.status=="SOFTWARE_APPLIED"

class SceneGateway:
    def __init__(self, manifest, resolve_source, apply_pose=None, restore_pose=None, binding=Binding.UNQUALIFIED):
        if not isinstance(manifest,PreparedManifest) or not callable(resolve_source):
            raise TypeError("Frozen prepared manifest and live source resolver required")
        if binding not in (Binding.UNQUALIFIED,Binding.SOFTWARE_TEST):
            raise ValueError("Native binding is unqualified; unsupported qualification claim")
        self.manifest=manifest
        self.resolve_source=resolve_source
        self.apply_pose=apply_pose
        self.restore_pose=restore_pose
        self.binding=binding
        self.session=None
        self.generation=None
        self._last_sequence=0
        self._expected_token=None
        self._busy=False
        self.faulted=False

    def sync_authority(self,session,generation):
        if self._busy:
            raise RuntimeError("Cannot replace authority during a transaction")
        if not isinstance(session,str) or not session or not isinstance(generation,int) or generation<0:
            raise ValueError("Explicit session and nonnegative generation required")
        if session==self.session and self.generation is not None and generation<self.generation:
            raise ValueError("Authority cannot roll back to an earlier generation")
        if (session,generation)!=(self.session,self.generation):
            self.session,self.generation=session,generation
            self._expected_token=None
            self._last_sequence=0

    def authorize_capture(self,token):
        if self._busy or self.faulted or not isinstance(token,CaptureToken):
            return False
        if (token.session,token.generation)!=(self.session,self.generation):
            return False
        if self._expected_token is not None or token.sequence<=self._last_sequence:
            return False
        self._expected_token=token
        self._last_sequence=token.sequence
        return True

    def revoke_capture(self,token):
        if self._busy or token!=self._expected_token:
            return False
        self._expected_token=None
        return True

    def commit(self,request):
        if self.faulted:
            return CommitResult("FAULTED","Failed restoration requires an explicit native recovery decision")
        if self._busy or not isinstance(request,CompletionRequest):
            return CommitResult("REJECTED","Invalid or reentrant completion request")
        if request.token!=self._expected_token or (request.token.session,request.token.generation)!=(self.session,self.generation):
            return CommitResult("REJECTED","Stale, cancelled, duplicate or unauthorized capture token")
        # Consume intent before any callback. Failed validation also needs fresh intent.
        self._expected_token=None
        self._busy=True
        try:
            return self._commit_consumed(request)
        finally:
            self._busy=False

    def _commit_consumed(self,request):
        target=self.manifest.find(request.source_id)
        if target is None:
            return CommitResult("REJECTED","Source is outside prepared working set")
        if request.operation not in target.operations:
            return CommitResult("REJECTED","Operation not admitted for target")
        if not isinstance(request.initial_pose,Pose) or not isinstance(request.preview_pose,Pose):
            return CommitResult("REJECTED","Finite immutable transform required")
        if request.operation=="Place" and request.preview_pose.rotation!=request.initial_pose.rotation:
            return CommitResult("REJECTED","Place must preserve captured orientation")
        if request.operation=="Aim" and request.preview_pose.position!=request.initial_pose.position:
            return CommitResult("REJECTED","Aim must preserve captured camera position")
        try:
            current=self.resolve_source(request.source_id)
        except Exception:
            return CommitResult("REJECTED","Live source revalidation failed")
        reason=admission_reason(current)
        if reason:
            return CommitResult("REJECTED",reason)
        if (current.source_id,current.revision,current.pose)!=(target.source.source_id,target.source.revision,target.source.pose):
            return CommitResult("REJECTED","Prepared source identity, relevant revision or transform changed")
        if request.source_revision!=current.revision or request.initial_pose!=current.pose:
            return CommitResult("REJECTED","Captured source revision or initial transform is stale")
        if self.binding!=Binding.SOFTWARE_TEST:
            return CommitResult("UNQUALIFIED","Native Blender operator/context/undo binding has not passed Phase 1")
        if not callable(self.apply_pose) or not callable(self.restore_pose):
            return CommitResult("REJECTED","Explicit apply and restore callbacks required")
        try:
            if self.apply_pose(current.source_id,request.preview_pose) is not True:
                raise RuntimeError("Transaction did not confirm application")
            after=self.resolve_source(current.source_id)
            if admission_reason(after) or after.source_id!=current.source_id or after.pose!=request.preview_pose or after.revision==current.revision:
                raise RuntimeError("Transaction result failed source verification")
            return CommitResult("SOFTWARE_APPLIED","Injected contract transaction only; native undo remains unqualified",after.revision)
        except Exception:
            # Restore only admitted target state captured immediately before write.
            try:
                restored=self.restore_pose(current.source_id,current.pose)
                after=self.resolve_source(current.source_id)
                if restored is not True or admission_reason(after) or after.source_id!=current.source_id or after.pose!=current.pose:
                    raise RuntimeError("Restoration failed verification")
                return CommitResult("ROLLED_BACK","Injected write failed; original supported transform restored")
            except Exception:
                self.faulted=True
                return CommitResult("FAULTED","Write failed and restoration could not be confirmed")
