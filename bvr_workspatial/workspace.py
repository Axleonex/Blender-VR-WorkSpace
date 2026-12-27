"""Module selection and pending edits owned by one application instance."""
from dataclasses import dataclass, field
from .coordinates import Pose, compose, inverse, transform_point
from .capture.recorder import RecorderState
from .tools.shape import append_point

GROUPS = {"STAGE":"Shape & Dress","KEYS":"Animate & Frame","CAMERA":"Animate & Frame",
          "PUPPET":"Rehearse & Capture","MOCAP":"Rehearse & Capture"}
SWITCHES = {"SHAPE":"STAGE","FRAME":"CAMERA","ACT":"PUPPET","KEYS":"KEYS","BODY":"MOCAP"}
AUTHOR = {"EXTRUDE","DAB","CUE","POSE_A","POSE_B"}


def commands(mode):
    shared = {"CANCEL","UNDO","EXIT",*SWITCHES}
    if mode == "STAGE":
        return shared | {"SELECT","PLACE","AIM","FREE_GRAB","PRECISION","NUDGE","APPLY",
                         "PARK","RESUME","DISCARD","EXTRUDE","DAB","CUE"}
    if mode == "KEYS":
        return shared | {"POSE_A","POSE_B"}
    take = shared | {"CALIBRATE","REHEARSE","ARM","START","STOP","REVIEW","DISCARD"}
    if mode in ("PUPPET","MOCAP"):
        take.add("SNAP_POSE")
    if mode == "PUPPET":
        take.update(("PARK","RESUME","PRECISION"))
    return take


def busy_reason(app):
    recorder = app.performer.recorder if app.performer else app.recorder
    if recorder.state == RecorderState.RECORDING:
        return "Recording - Stop before switching"
    if recorder.state == RecorderState.ARMED:
        return "Armed - Discard before switching"
    if recorder.state == RecorderState.REVIEW:
        return "Take pending - exit and Apply or Discard"
    if app.job or app.interaction.snapshot.capture:
        return "Pending edit - Apply or Cancel first"
    return ""


def switch(app,mode):
    reason = busy_reason(app)
    if reason:
        app.status = reason
        return
    if app.xr:
        app.status = "Exit VR - prepare " + GROUPS[mode] + " on desktop"
        return
    app.settings().mode = mode
    app.status = "Select target and prepare " + GROUPS[mode]


@dataclass
class Edit:
    kind: str
    target: object
    revision: tuple
    scene: int
    frame: int
    payload: tuple = ()
    lines: tuple = ()
    points: list = field(default_factory=list)
    poses: list = field(default_factory=lambda:[None,None])
    drag: str = ""
    owner: str = ""
    offset: object = None
    consumed: bool = False

    def show_poses(self,units):
        self.lines = tuple(v for p in self.poses if p for axis in range(3)
                           for v in (p.position,transform_point(p,tuple(.25*units if i==axis else 0 for i in range(3)))))
        if all(self.poses):
            self.lines += tuple(p.position for p in self.poses)

    def sample(self,hand,units):
        if self.drag == "CUE":
            tip = transform_point(hand,(0,0,-.15*units))
            if append_point(self.points,tip,.003*units):
                self.lines = tuple(v for pair in zip(self.points,self.points[1:]) for v in pair)
        elif self.drag:
            index = int(self.drag == "POSE_B")
            pose = compose(hand,self.offset)
            self.poses[index] = pose
            self.show_poses(units)


def begin(app,command,role):
    from .geometry_gateway import hit,preview,revision
    from .blender_gateway import object_pose
    if app.interaction.snapshot.capture or command not in commands(app.mode):
        raise ValueError("Finish the edit and prepare the correct module")
    if role:
        app.role = role
        app._require_roles()
    hand = app._hand() if role else None
    settings = app.settings()
    scene = app.context.scene
    keys = command in ("POSE_A","POSE_B")
    if app.job and (not keys or app.job.kind != "POSES" or app.job.drag):
        raise ValueError("Apply or cancel the pending preview")
    if app.job:
        obj = app.job.target
    elif hand and command in ("EXTRUDE","DAB"):
        hits = []
        for candidate in app.object_refs.values():
            if candidate.type != "MESH":
                continue
            try:
                _,center = hit(candidate,hand,0)
            except ValueError:
                continue
            from mathutils import Vector
            distance = (candidate.matrix_world @ center - Vector(hand.position)).length
            if distance <= 100 * app.units:
                hits.append((distance,candidate))
        if not hits:
            raise ValueError("Aim at a prepared mesh")
        obj = min(hits,key=lambda row:row[0])[1]
    else:
        obj = app.context.view_layer.objects.active
        if keys and len(app.object_refs)==1:
            obj = next(iter(app.object_refs.values()))
    if obj is None or obj not in app.object_refs.values():
        raise ValueError("Activate a mesh in the prepared set")
    stamp = revision(obj)
    job = app.job or Edit("POSES" if keys else command,obj,stamp,scene.session_uid,scene.frame_current)
    if stamp != job.revision or scene.frame_current != job.frame:
        raise ValueError("Stale preview - cancel and prepare again")
    if command in ("EXTRUDE","DAB"):
        job.payload,job.lines = preview(obj,command,hand,settings)
    elif command == "CUE":
        if not role:
            raise ValueError("Select Draw cue in VR and hold trigger to draw")
        job.drag,job.owner = command,role
        job.sample(hand,app.units)
    else:
        pose = object_pose(obj)
        if role:
            job.drag,job.owner = command,role
            job.offset = compose(inverse(hand),pose)
            job.sample(hand,app.units)
        else:
            delta = settings.pose_offset
            job.poses[int(command=="POSE_B")] = Pose(tuple(a+b for a,b in zip(pose.position,delta)),pose.rotation)
            job.show_poses(app.units)
    app.job = job
    app.status = command + " - " + obj.name + " - pending"


def apply(app):
    from .geometry_gateway import commit
    job = app.job
    if job.drag:
        raise ValueError("Release trigger first")
    if job.kind == "POSES":
        if app.xr:
            raise ValueError("Exit VR before applying poses")
        if not all(job.poses):
            raise ValueError("Set poses A and B")
    app.job = None
    app._own_write = True
    try:
        commit(job)
    finally:
        app._own_write = False
    app._observed_source_revision = app.source_state_signature()
    app._source_changed_pending = False
    app.persistence.source_changed(app._observed_source_revision,applied=True)
    app._refresh_pending = True
    app.status = ("Applied muted pose track" if job.kind=="POSES" else "Applied " + job.kind) + " - save outside VR"
