"""Main-thread coordinator. Draw/input adapters never publish source animation."""
from dataclasses import dataclass, replace
from collections import deque
from fractions import Fraction
from math import radians
from time import monotonic_ns, perf_counter
from uuid import uuid4
from .coordinates import Pose, compose, inverse, rotate_vector, transform_point
from . import workspace
from .navigation import Navigation, NavInput
from .interaction import Interaction, State
from .spatial_feedback import Proxy, PreparedPicking
from .tools.stage import place, aim, capture_grab, free_grab
from .precision import translation_nudge, rotation_nudge
from .recovery import ParkedSlot
from .persistence import Persistence
from .diagnostics import Diagnostics, OverloadSettings, OverloadMonitor
from .capture.schema import CaptureIdentity, Channel, ChannelKind, Observation, Pose as RecordedPose, FrameRate, Validity
from .capture.recorder import Recorder, RecorderState, CaptureLimits

_INSTANCE = None

@dataclass(frozen=True)
class Display:
    status: str
    operation: str
    role: str
    menu: tuple
    preview: object
    hand: object
    viewer: object
    viewer_scale: float
    persistence: str
    information: tuple
    proxies: tuple
    current_pose: Pose | None = None
    transform_values: tuple = ()
    capture_values: tuple = ()
    camera_frustum: tuple = ()
    trajectory: tuple = ()
    navigation_lines: tuple = ()
    navigation_target: tuple | None = None
    author_lines: tuple = ()
    pending: str = ""

def object_pose(obj):
    matrix = obj.matrix_world
    return Pose(tuple(matrix.translation), tuple(matrix.to_quaternion()))

def get(context=None):
    global _INSTANCE
    if _INSTANCE is None and context is not None:
        _INSTANCE = Application(context)
    return _INSTANCE

def shutdown():
    global _INSTANCE
    if _INSTANCE is not None:
        _INSTANCE.close()
    _INSTANCE = None

class Application:
    def __init__(self, context):
        self.context = context
        self.interaction = Interaction()
        self.job = None
        self.studio = None
        self.prepared = None
        self.parked = ParkedSlot()
        self.persistence = Persistence("initial")
        self.diagnostics = Diagnostics(256)
        self.xr = None
        self.navigation = Navigation()
        self.navigation_feedback = None
        self.renderer = None
        self.manifest = None
        self.gateway = None
        self.picking = None
        self.targets = {}
        self.object_refs = {}
        self.role = "RIGHT"
        self.capture_role = None
        self.calibrated_role = None
        self.operation = "Place"
        self.mode = "STAGE"
        self.preview = None
        self.grab = None
        self.mapping = None
        self.recorder = Recorder()
        self.performer = None
        self.rig_contract = None
        self.rig_preview = None
        self.object_preview = None
        self.reference_take = None
        self.reference_merge = None
        self.status = "Prepare a selected working set"
        self.last_native = None
        self.last_serial = -1
        self.native_identity = None
        self.origin_identity = None
        self.units = 1.0
        self.steps_m = (0.001, 0.01, 0.1)
        self.step_index = 1
        self.precision = False
        self.sample_period_ns = 50_000_000
        self.last_sample = -1
        self._closed = False
        self._refresh_pending = False
        self._source_changed_pending = False
        self._own_write = False
        self._observed_source_revision = None
        self._trajectory_points = deque(maxlen=256)
        self._capture_stopped_ns = None
        self._review_frames = ()
        self._review_times = ()
        self._review_started_ns = None
        self._measuring = []
        self.overload = None
        self._overlay_setting = None
        self.display = Display(self.status,self.operation,self.role,(),None,None,None,1.0,"Not applied",(),())


    def _capture_feedback(self, now_ns):
        recorder = self.performer.recorder if self.performer else self.recorder
        state = recorder.state
        label = {RecorderState.REVIEW: "Stopped", RecorderState.APPLIED: "Applied",
                 RecorderState.DISCARDED: "Discarded"}.get(state, state.value)
        started = getattr(recorder, "_started", None)
        take = recorder.take
        if started is None and take is not None:
            started = take.started_at_ns
        end = now_ns if state == RecorderState.RECORDING else max(
            getattr(recorder, "_last_global", None) or started or now_ns,
            self._capture_stopped_ns or started or now_ns)
        if take is not None and take.gaps:
            end = max(end, take.gaps[-1].start_time_ns)
        elapsed = max(0, end - started) if started is not None else 0
        limits = getattr(recorder, "_limits", None)
        remaining_ns = max(0, limits.max_duration_ns - elapsed) if limits else 0
        remaining_bytes = max(0, limits.max_payload_bytes - recorder.payload_bytes) if limits else 0
        gaps = len(take.gaps) if take is not None else 0
        values = ("CAPTURE " + label.upper() + " ELAPSED %.2f S" % (elapsed / 1e9),
                  "REMAIN %.2f S / %d SAMPLES / %d BYTES" %
                  (remaining_ns / 1e9, recorder.remaining_samples, remaining_bytes),
                  "GAPS %d / %s" % (gaps, (take.stop_reason if take else "NONE")[:40]))
        return values

    def _camera_frustum(self, pose):
        if self.mode != "CAMERA" or pose is None:
            return ()
        camera = self.capture_target.data
        if camera.type not in ("PERSP", "ORTHO"):
            return ()
        depth = 0.5 * self.units
        frame = camera.view_frame(scene=self.context.scene)
        if camera.type == "ORTHO":
            near = tuple((v.x, v.y, 0.0) for v in frame)
            far = tuple((v.x, v.y, -depth) for v in frame)
            pairs = [(near[i], near[(i+1) % 4]) for i in range(4)]
        else:
            near = ((0.0, 0.0, 0.0),) * 4
            far = tuple((v.x * depth / abs(v.z), v.y * depth / abs(v.z), -depth)
                        for v in frame)
            pairs = []
        pairs += [(near[i], far[i]) for i in range(4)]
        pairs += [(far[i], far[(i+1) % 4]) for i in range(4)]
        return tuple(transform_point(pose, p) for pair in pairs for p in pair)

    def cache_feedback(self, now_ns=None):
        """Main-thread cache only. Geometry and labels never query data in draw."""
        now_ns = monotonic_ns() if now_ns is None else now_ns
        capture = self.interaction.snapshot.capture
        current = capture.initial_pose if capture else None
        if current is None and self.mode == "CAMERA" and hasattr(self, "capture_target"):
            current = object_pose(self.capture_target)
        if current is None and self.targets:
            target = next(iter(self.targets.values()))
            obj = self.object_refs.get(target.source.source_id)
            try:
                current = object_pose(obj) if obj is not None else target.source.pose
            except ReferenceError:
                current = None
        values = []
        for label, pose in (("CURRENT", current), ("PREVIEW", self.preview)):
            if pose is not None:
                values.append(label + " XYZ SCENE UNITS " + " ".join("%.5g" % v for v in pose.position))
                values.append(label + " XYZ METRES " + " ".join("%.5g" % (v/self.units) for v in pose.position))
                values.append(label + " Q WXYZ " + " ".join("%.4f" % v for v in pose.rotation))
        values.append("STEP %.4g METRES / %.4g SCENE UNITS / %.3g DEGREES" %
                      (self.steps_m[self.step_index], self.steps_m[self.step_index]*self.units,
                       (0.1, 1, 5)[self.step_index]))
        points = tuple(self._trajectory_points)
        trajectory = tuple(p for a,b in zip(points, points[1:]) for p in (a[1], b[1]))
        pending = ""
        if self.job:
            pending = self.job.kind + " / " + self.job.target.name + " / PENDING"
        elif capture:
            target = self.object_refs.get(capture.source_id)
            pending = self.operation + " / " + getattr(target,"name",capture.source_id) + " / PENDING"
        self.display = replace(self.display, status=self.status, preview=self.preview,
                               author_lines=self.job.lines if self.job else (),pending=pending,
                               current_pose=current, transform_values=tuple(values),
                               capture_values=self._capture_feedback(now_ns),
                               camera_frustum=self._camera_frustum(self.preview or current),
                               trajectory=trajectory,
                               persistence=self.persistence.snapshot.status.value)
        return self.display

    def _cache_take_trajectory(self, take):
        self._trajectory_points.clear()
        if self.mode != "CAMERA":
            return
        rows = [row for row in take.observations if row.channel_id == "object"]
        # The take is already admitted; retain at most 256 points for presentation.
        stride = max(1, (len(rows)+255)//256)
        selected = rows[::stride][:255]
        if rows and (not selected or selected[-1] is not rows[-1]):
            selected.append(rows[-1])
        # Review trajectories stop at gaps; never draw a fabricated connecting segment.
        for row in selected:
            if take.gaps and any(g.start_time_ns <= row.observation_time_ns for g in take.gaps):
                break
            self._trajectory_points.append((row.observation_time_ns, row.pose.position))

    def settings(self):
        return self.context.scene.bvr_workspatial

    @property
    def immersive(self):
        return bool(self.xr and self.last_native and self.last_native.running)

    def prepare(self, objects=None):
        if self.xr:
            raise ValueError("Prepare working sets outside immersion")
        reason = workspace.busy_reason(self)
        if reason:
            raise ValueError(reason)
        self.prepared = False
        from .blender_gateway import prepare, BlenderSceneGateway
        settings = self.settings()
        objects = tuple(objects if objects is not None else self.context.selected_objects)
        if not objects:
            raise ValueError("Select admitted props, a camera or the reference rig")
        if settings.mode == "KEYS" and (len(objects)!=1 or objects[0].type!="MESH"):
            raise ValueError("Select exactly one mesh for two-pose animation")
        self.mode = settings.mode
        self.recorder = Recorder()
        self._refresh_pending = False
        self.manifest = self.gateway = self.picking = None
        self.targets = {}
        self.object_refs = {}
        if getattr(self,"object_preview",None) is not None:
            self.object_preview.close()
            self.object_preview = None
        if self.rig_preview is not None:
            self.rig_preview.close()
            self.rig_preview = None
        self.rig_contract = None
        self.units = 1.0 / self.context.scene.unit_settings.scale_length
        if self.mode in ("STAGE","CAMERA","KEYS") or (self.mode == "PUPPET" and objects[0].type != "ARMATURE"):
            self.manifest = prepare(self.context, objects, maximum_targets=32)
            self.gateway = BlenderSceneGateway(self.manifest)
            self.targets = {target.source.source_id: target for target in self.manifest.targets}
            from .blender_gateway import source_id
            self.object_refs = {source_id(obj): obj for obj in objects}
            self._prepare_picking()
        else:
            from .puppetry.rig_adapter import admit_rig
            self.rig_contract = admit_rig(objects[0])
            from .puppetry.preview import prepare_rig_preview
            self.rig_preview = prepare_rig_preview(objects[0], self.rig_contract)
            self.object_refs = {"rig": objects[0]}
        if self.mode == "CAMERA":
            cameras = [o for o in objects if o.type == "CAMERA"]
            if len(cameras) != 1:
                raise ValueError("Camera mode requires exactly one selected camera")
            self.capture_target = cameras[0]
        elif self.mode in ("PUPPET","MOCAP"):
            self.capture_target = objects[0]
            if self.mode == "PUPPET" and objects[0].type != "ARMATURE":
                from .puppetry.preview import prepare_object_preview
                self.object_preview = prepare_object_preview(objects[0])
        self.interaction.invalidate("Working set prepared", suspended=False)
        self.preview = None
        self.mapping = None
        if self.performer:
            self.performer.close() if hasattr(self.performer,"close") else None
            self.performer = None
        self._observed_source_revision = self.source_state_signature()
        self._source_changed_pending = False
        self._review_frames = ()
        self.reference_take = None
        self.reference_merge = None
        self.prepared = True
        self.status = self.mode + " prepared - enter VR and confirm roles"
        self._trajectory_points.clear()
        self.cache_feedback()
        return len(objects)

    def _prepare_picking(self):
        proxies = []
        for target in self.manifest.targets:
            b = target.proxy_bounds
            center = tuple((b[i]+b[i+3])*0.5 for i in range(3))
            radius = max(0.025*self.units,sum((b[i+3]-b[i])**2 for i in range(3))**0.5*0.5)
            proxies.append(Proxy(target.source.source_id,target.source.revision,center,radius))
        self.picking = PreparedPicking(tuple(proxies),32)

    def refresh(self):
        if not self.manifest:
            return
        from .blender_gateway import prepare, BlenderSceneGateway
        from .blender_gateway import resolve
        objects = tuple(resolve(uid,self.context) for uid in self.object_refs)
        if any(obj is None for obj in objects):
            raise ValueError("Prepared source deleted; exit VR and prepare a new set")
        self.object_refs = dict(zip(self.object_refs,objects))
        self.manifest = prepare(self.context, objects, maximum_targets=32)
        self.targets = {t.source.source_id:t for t in self.manifest.targets}
        self.gateway = BlenderSceneGateway(self.manifest)
        self._prepare_picking()
        self._refresh_pending = False
        self._observed_source_revision = self.source_state_signature()
        self._source_changed_pending = False

    def source_state_signature(self):
        import hashlib
        from .blender_gateway import describe
        if self.rig_contract:
            from .puppetry.rig_adapter import rig_source_revision
            values=(rig_source_revision(self.capture_target,self.rig_contract),)
        else:
            values=tuple(describe(obj).revision for obj in self.object_refs.values())
        return hashlib.sha256(repr(values).encode()).hexdigest()

    def observe_source_changes(self):
        if not self._source_changed_pending or self._own_write:
            return
        self._source_changed_pending = False
        try:
            revision = self.source_state_signature()
        except (ValueError,ReferenceError):
            revision = "source-unavailable-" + uuid4().hex
        if revision != self._observed_source_revision:
            self._observed_source_revision = revision
            self.persistence.source_changed(revision,applied=False)
            self.invalidate("Prepared source changed")
            self._refresh_pending = self.manifest is not None

    def prepare_review(self, take):
        self._cache_take_trajectory(take)
        groups={}
        for row in take.observations:
            channel=next(c for c in take.channels if c.channel_id==row.channel_id)
            if channel.kind == ChannelKind.RAW:
                continue
            groups.setdefault(row.observation_time_ns,[]).append((row.channel_id,row.pose))
        self._review_times=tuple(sorted(groups))
        self._review_frames=tuple(tuple(groups[t]) for t in self._review_times)
        self._review_started_ns=monotonic_ns()
        if not self._review_times:
            raise ValueError("No solved observations available for preview review")

    def replay_review(self, now):
        if not self._review_frames:
            return
        from bisect import bisect_right
        length=self._review_times[-1]-self._review_times[0]
        elapsed=(now-self._review_started_ns) % (length+1) if length else 0
        index=max(0,bisect_right(self._review_times,self._review_times[0]+elapsed)-1)
        frame=self._review_frames[index]
        if self.rig_preview and not self.rig_preview.closed:
            basis=tuple((cid.removeprefix("bone:"),Pose(p.position,p.rotation)) for cid,p in frame if cid.startswith("bone:"))
            if basis:
                self.rig_preview.update_basis(basis)
        else:
            for cid,p in frame:
                if cid=="object":
                    self.preview=Pose(p.position,p.rotation)
                    if getattr(self,"object_preview",None) is not None:
                        self.object_preview.update(self.preview)

    def start(self, context):
        if not self.studio and (self.job or self.prepared is False or not self.object_refs or
                getattr(self.settings(),"mode",self.mode) != self.mode):
            raise ValueError("Resolve pending edits and prepare the selected workflow first")
        from .native_xr import NativeXR
        self.context = context
        self.xr = NativeXR(context, profile=self.settings().profile)
        try:
            if hasattr(self.xr,"set_palette"):
                self.xr.set_palette(self.mode)
            if self.mode == "MOCAP":
                self.xr.configure_body_trackers(True)
            self.last_native = self.xr.start()
            if not self.last_native.running and not self.last_native.reason.startswith("Waiting for native session startup"):
                raise ValueError(self.last_native.reason)
            self._startup_deadline_ns = monotonic_ns() + 10_000_000_000
            self.native_identity = (self.last_native.session,self.last_native.generation)
            self.last_serial = -1
            for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot"):
                setattr(self.settings(),field,False)
            self.origin_identity = self._origin() if self.last_native.running else None
            self.interaction = Interaction(self.last_native.session)
            if self.gateway:
                self.gateway.sync_authority(self.interaction.session,self.interaction.snapshot.generation)
            xr_settings = context.window_manager.xr_session_settings
            self._overlay_setting = xr_settings.show_custom_overlays
            xr_settings.show_custom_overlays = True
            from .ui import SpatialRenderer
            self.renderer = SpatialRenderer()
            self.renderer.start()
            self.status = ("VR running; hardware validity UNKNOWN" if self.last_native.running
                           else "Waiting for headset/session; keep PC VR connected")
            self._closed = False
        except Exception:
            self.close()
            raise

    def _origin(self):
        state = self.context.window_manager.xr_session_state
        if state is None:
            raise ValueError("No active VR headset/session. Connect PC VR, then retry Enter VR.")
        # Runtime recenter/reference changes end intent; viewer scale stays a separate value.
        return str((tuple(state.navigation_location),tuple(state.navigation_rotation),
                    float(state.navigation_scale)))

    def _hand(self, snapshot=None):
        snapshot = snapshot or self.last_native
        if not snapshot:
            raise ValueError("No XR observation")
        role = "left_hand" if self.role == "LEFT" else "right_hand"
        hand = dict(snapshot.poses).get(role)
        if hand is None:
            raise ValueError("Selected controller pose unavailable")
        return hand

    def _require_roles(self, body=False):
        settings = self.settings()
        fields = ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot") if body else (("confirm_left",) if self.role == "LEFT" else ("confirm_right",))
        if not all(getattr(settings,name) for name in fields):
            raise ValueError("Confirm each role correspondence for this session before capture")

    def _current_identity(self):
        from .blender_gateway import describe
        if self.rig_contract:
            from .puppetry.rig_adapter import rig_source_revision
            revision = rig_source_revision(self.capture_target,self.rig_contract)
        else:
            revision = describe(self.capture_target).revision
        native = self.last_native
        calibration = self.performer.calibration.fingerprint if self.performer and hasattr(self.performer,"calibration") else self.calibration_id
        return CaptureIdentity(revision,native.generation,0,native.session,calibration,self.origin_identity)

    def calibrate(self):
        self._require_roles(self.mode == "MOCAP")
        if self.recorder.state in (RecorderState.ARMED,RecorderState.RECORDING) or (self.performer and self.performer.recorder.state in (RecorderState.ARMED,RecorderState.RECORDING)):
            raise ValueError("Stop/discard the armed performance before calibration changes")
        hand = self._hand()
        self.calibrated_role = self.role
        if self.mode in ("CAMERA","PUPPET") and self.capture_target.type != "ARMATURE":
            self.mapping = compose(inverse(hand),object_pose(self.capture_target))
            self.calibration_id = uuid4().hex
            self.capture_identity = self._current_identity()
            self.status = "Rigid offset calibrated; source remains unchanged"
        elif self.mode in ("MOCAP","PUPPET"):
            self._calibrate_rig()
        else:
            self.status = "Controller roles confirmed; select a target"
        self.interaction.resume_session()
        self.cache_feedback()

    def _calibrate_rig(self):
        # Implemented below through the common calibrated rig session.
        from .tools.live_mocap import create_native_session
        self.performer = create_native_session(
            self.capture_target,self.rig_contract,self.last_native,
            self.origin_identity,self.units,self.mode,self.role,
            self.settings().manual_unknown, preview=self.rig_preview)
        self.capture_identity = self.performer.identity
        if self.mode == "PUPPET":
            self.select_puppet_control(self.settings().puppet_control)
        self.status = "Rig calibrated; preview is owned copy; validity UNKNOWN"

    def select_puppet_control(self, control):
        if self.performer is None or self.mode != "PUPPET":
            raise ValueError("Calibrate a puppet rig first")
        self.performer.select_control(control)
        self.reference_merge = None
        self.status = "Puppet control " + control + "; same neutral calibration"

    def _limits(self):
        # Explicit 10-second reference envelope; byte/storage admission is checked before arming.
        return CaptureLimits(7000,10_000_000_000,16*1024*1024,64,256*1024*1024)

    def arm(self):
        self._require_roles(self.mode == "MOCAP")
        if self.context.screen and self.context.screen.is_animation_playing:
            raise ValueError("Stop scene animation playback before arming")
        self._review_frames = ()
        if not self.settings().manual_unknown:
            raise ValueError("Native validity UNKNOWN: explicitly choose limited manual-stop mode before Arm")
        if self.overload and self.overload.overloaded:
            raise ValueError("Measured service overload prevents arming")
        if self.mode in ("MOCAP","PUPPET") and self.performer:
            self.performer.release_activation()
            token = self.performer.arm()
            if not token:
                raise ValueError("Rig capture admission refused")
        else:
            if self.mapping is None:
                raise ValueError("Calibrate offset before arming")
            self.capture_identity = self._current_identity()
            channel = Channel("object",ChannelKind.SOLVED,
                              "camera" if self.mode == "CAMERA" else "object",
                              units="scene-units",reference_frame=self.origin_identity,
                              calibration_id=self.calibration_id,provenance="rigid-controller-offset")
            scene = self.context.scene
            self.recorder.arm((channel,),self.capture_identity,self._limits(),
                              frame_rate=FrameRate(scene.render.fps,Fraction(str(scene.render.fps_base))),
                              starting_frame=scene.frame_current)
        self._capture_stopped_ns = None
        self._trajectory_points.clear()
        self.status = "Armed; choose Start explicitly"
        self.cache_feedback()

    def stop_take(self, reason="explicit-stop"):
        self._capture_stopped_ns = monotonic_ns()
        if self.performer:
            take = self.performer.stop()
        else:
            take = self.recorder.stop(self.recorder.token,reason=reason)
        if self.reference_take is not None and self.performer and hasattr(self.performer,"merge_reference"):
            self.reference_merge = self.performer.merge_reference(self.reference_take,take)
        self._cache_take_trajectory(take)
        self.status = "Review: " + str(len(take.observations)) + " samples; not applied or saved"
        self.cache_feedback()
        return take

    def review_take(self):
        return self.performer.review if self.performer else self.recorder.take

    def publish(self):
        if self.immersive:
            raise ValueError("Exit VR before publishing an animation take")
        from .capture.take_gateway import publish_take, publish_reference_pass
        take = self.review_take()
        if take is None:
            raise ValueError("No reviewed take")
        mapping = self.performer.publication_mapping if self.performer else {"object": ""}
        reviewed = self.reference_merge or take
        publisher = publish_reference_pass if self.reference_merge else publish_take
        self._own_write = True
        try:
            result = publisher(self.context,self.capture_target,reviewed,mapping=mapping,
                                  current_identity=take.identity,
                                  expected_revision=take.identity.source_revision,
                                  allow_unknown=self.settings().manual_unknown)
        finally:
            self._own_write = False
        if not result.applied:
            self.status = "Publication rejected: " + result.reason
            raise ValueError(self.status)
        if self.performer:
            self.performer.recorder.mark_applied(take.take_id,result.receipt)
        else:
            self.recorder.mark_applied(take.take_id,result.receipt)
        self._observed_source_revision = self.source_state_signature()
        self._source_changed_pending = False
        self.persistence.source_changed(take.take_id,applied=True)
        self.status = "Applied to scene; use Save outside VR"
        return result

    def command(self, command, role=None, entry=None, edge="PRESS"):
        command = command.upper()
        if self.studio:
            if command == "EXIT":
                self.close()
            else:
                self.status = "Use the Studio palette"
            return
        if edge == "RELEASE" and command in workspace.AUTHOR:
            if self.job and self.job.owner == role and self.job.drag == command:
                self.job.drag = ""
                if command == "CUE" and len(self.job.points)<2:
                    self.cancel()
                    self.status = "Move the controller while holding trigger"
                elif self.job.kind == "POSES":
                    self.status = ("Exit VR to apply both poses" if all(self.job.poses)
                                   else "Set the other pose")
            if role and self.job and self.xr and hasattr(self.xr,"select_command"):
                next_command = "APPLY"
                if self.job.kind == "POSES":
                    next_command = "EXIT" if all(self.job.poses) else ("POSE_B" if self.job.poses[0] else "POSE_A")
                self.xr.select_command(role,next_command)
            return
        if edge == "PRESS":
            if command in workspace.SWITCHES:
                workspace.switch(self,workspace.SWITCHES[command])
                return
            if command in workspace.AUTHOR:
                if not self.prepared or self.settings().mode != self.mode:
                    raise ValueError("Prepare the selected workflow first")
                if self.overload and self.overload.overloaded:
                    raise ValueError("Service overloaded")
                workspace.begin(self,command,role)
                self.cache_feedback()
                return
            if self.job:
                if command == "APPLY":
                    workspace.apply(self)
                elif command == "CANCEL":
                    self.cancel()
                    self.status = "Cancelled - source unchanged"
                elif command == "EXIT" and self.job.kind == "POSES" and not self.job.drag:
                    self.close()
                else:
                    self.status = "Pending edit - Apply or Cancel first"
                return
            if command == "CANCEL" and role:
                current = self.performer.recorder if self.performer else self.recorder
                if current.state == RecorderState.RECORDING:
                    command = "STOP"
                elif current.state == RecorderState.ARMED:
                    command = "DISCARD"
        if role and edge == "PRESS" and command in ("SELECT","CALIBRATE"):
            if self.interaction.snapshot.capture and role != self.capture_role:
                return
            self.role = role
        if edge == "PRESS" and command in ("SELECT","ARM","START","SNAP_POSE") and self.overload and self.overload.overloaded:
            raise ValueError("Measured service overload; wait for sustained recovery")
        if edge == "RELEASE":
            if command == "SELECT" and self.interaction.snapshot.capture and (role is None or role == self.capture_role):
                self.apply_stage()
            self.interaction.released(self.interaction.snapshot.generation)
            self.cache_feedback()
            return
        if command in ("PLACE","AIM","FREE_GRAB"):
            self.cancel()
            self.operation = {"PLACE":"Place","AIM":"Aim","FREE_GRAB":"FreeGrab"}[command]
            self.status = self.operation + " selected"
        elif command == "SELECT":
            self.select()
        elif command == "APPLY":
            self.apply_stage() if self.mode == "STAGE" else self.publish()
        elif command == "CANCEL":
            self.cancel()
        elif command == "PRECISION" and self.mode == "PUPPET" and self.performer:
            controls = ("head","left_hand","right_hand")
            index = entry.step_index if entry and entry.step_index is not None else (controls.index(self.settings().puppet_control)+1)%3
            self.settings().puppet_control = controls[index]
            self.select_puppet_control(controls[index])
        elif command == "PRECISION":
            self.precision = True
            if entry and entry.step_index is not None:
                self.step_index = entry.step_index
            self.status = "Precision " + str(self.steps_m[self.step_index]) + " m"
        elif command == "NUDGE":
            c = self.interaction.snapshot.capture
            if c is None:
                raise ValueError("Select a target before precision adjustment")
            self.precision = True
            axis = entry.axis if entry else 0
            direction = entry.direction if entry else 1
            if entry and entry.rotation:
                p = rotation_nudge(c.preview_pose,axis,direction,radians((0.1,1,5)[self.step_index]))
            else:
                p = translation_nudge(c.preview_pose,axis,direction,self.steps_m[self.step_index]*self.units)
            self.interaction.preview(c.token,p)
            self.preview = p
        elif command == "UNDO":
            import bpy
            self.invalidate("Undo")
            if bpy.ops.ed.undo.poll():
                bpy.ops.ed.undo()
                self._refresh_pending = True
            else:
                raise ValueError("Blender Undo unavailable in current context")
        elif command in ("SET_REFERENCE","PARK") and self.mode == "PUPPET" and self.performer:
            self.reference_take = self.review_take()
            if self.reference_take is None:
                raise ValueError("Stop and review a first pass before choosing a reference")
            self.performer.set_reference(self.reference_take)
            self.status = "Immutable reference selected; discard/rearm for next selected-control pass"
        elif command == "PARK":
            c = self.interaction.snapshot.capture
            if c is None:
                raise ValueError("No preview to park")
            self.parked.park("Parked preview",c,self.origin_identity,self.settings().profile)
            self.cancel()
            self.status = "One preview parked; choose Resume or Discard"
        elif command == "RESUME" and self.mode == "PUPPET" and self.performer:
            if self.reference_take is None:
                raise ValueError("Choose a reviewed reference first")
            self.performer.set_reference(self.reference_take)
            self.status = "Reference playback prepared on preview"
        elif command == "RESUME":
            self.resume()
        elif command == "DISCARD":
            if self.mode == "STAGE":
                self.parked.discard()
            elif self.performer:
                self.performer.discard()
            else:
                self.recorder.discard(self.recorder.token)
            self.status = "Discarded; original source unchanged"
        elif command == "EXIT":
            self.close()
        elif command == "CALIBRATE":
            self.calibrate()
        elif command == "REHEARSE":
            if self.mapping is None and self.performer is None:
                raise ValueError("Calibrate first")
            self._review_frames = ()
            self.status = "Rehearsing; original source unchanged"
        elif command == "ARM":
            self.arm()
        elif command == "START":
            if self.performer:
                self.performer.start(monotonic_ns())
            else:
                self.recorder.start(self.recorder.token,monotonic_ns(),self._current_identity())
            self.status = "Recording bounded take; not saved"
        elif command == "STOP":
            self.stop_take()
        elif command == "REVIEW":
            take = self.review_take()
            if take is None:
                raise ValueError("Stop recording before review")
            self.prepare_review(take)
            self.status = "Review playback on preview; exit VR to Apply"
        elif command == "SNAP_POSE":
            if not self.performer:
                raise ValueError("Snap Pose requires calibrated rig preview")
            self.performer.snap_pose(str(uuid4()))
            self.status = "Pose snapshot ready for review; exit VR to Apply"
        else:
            raise ValueError("Unknown command")
        self.cache_feedback()

    def select(self):
        self._require_roles()
        if self.mode != "STAGE":
            self.calibrate()
            return
        hand = self._hand()
        hit = self.picking.pick(hand.position,rotate_vector(hand.rotation,(0,0,-1)),100*self.units)
        if not hit:
            self.status = "Ray misses prepared targets"
            return
        source = self.targets[hit.source_id].source
        token = self.interaction.activate(source.source_id,source.revision,self.operation,
                                          source.pose,self.interaction.snapshot.generation)
        if token is None:
            raise ValueError("Capture requires fresh release and activation")
        self.gateway.sync_authority(self.interaction.session,self.interaction.snapshot.generation)
        self.gateway.authorize_capture(token)
        self.capture_role = self.role
        self.grab = capture_grab(source.pose,hand,self.settings().gain)
        self.preview = source.pose
        self.precision = False
        self.status = self.operation + " preview; release to Apply, Cancel to discard"

    def apply_stage(self):
        c = self.interaction.snapshot.capture
        if c is None:
            return None
        request = self.interaction.complete(c.token)
        if request is None:
            return None
        self._own_write = True
        try:
            result = self.gateway.commit(request)
        finally:
            self._own_write = False
        if not result.applied:
            self.status = "Apply rejected: " + result.reason
            return result
        self._observed_source_revision = self.source_state_signature()
        self._source_changed_pending = False
        self.persistence.source_changed(self._observed_source_revision,applied=True)
        self.preview = None
        self._refresh_pending = True
        self.status = "Applied to scene; not saved"
        return result

    def cancel(self):
        if self.job:
            self.job.consumed = True
            self.job = None
        c = self.interaction.snapshot.capture
        if c:
            self.gateway.revoke_capture(c.token)
            self.interaction.cancel(c.token)
        self.preview = None
        self.grab = None
        self.capture_role = None
        self.precision = False

    def resume(self):
        p = self.parked.preview
        if p is None:
            raise ValueError("No parked preview")
        source = self.targets.get(p.source_id)
        if source is None:
            raise ValueError("Parked source not prepared")
        resumed = self.parked.prepare_resume(source.source.source_id,source.source.revision,
                    self.origin_identity,self.settings().profile,self._hand())
        self.interaction.resume_session()
        self.interaction.released(self.interaction.snapshot.generation)
        token = self.interaction.activate(p.source_id,p.source_revision,p.operation,p.initial_pose,
                                         self.interaction.snapshot.generation)
        if token is None:
            raise ValueError("Fresh resume activation required")
        self.gateway.sync_authority(self.interaction.session,self.interaction.snapshot.generation)
        self.gateway.authorize_capture(token)
        self.interaction.preview(token,p.preview_pose)
        self.capture_role = self.role
        self.grab = resumed.grab_reference
        self.preview = p.preview_pose
        self.operation = p.operation
        self.parked.discard()

    def invalidate(self, reason):
        if self.studio and reason != "Viewer navigation changed origin":
            self.studio.reset(reason,True)
        self.cancel()
        self.interaction.invalidate(reason)
        if self.gateway:
            self.gateway.sync_authority(self.interaction.session,self.interaction.snapshot.generation)
        if self.recorder.state == RecorderState.RECORDING:
            self.recorder.interrupt(self.recorder.token,monotonic_ns(),reason)
        elif self.recorder.state == RecorderState.ARMED:
            self.recorder.discard(self.recorder.token)
        if self.performer and hasattr(self.performer,"invalidate"):
            self.performer.invalidate(reason)
        self.mapping = None
        self.status = reason + "; fresh calibration/activation required"

    def navigation_locked(self):
        return bool(self.job or self.interaction.snapshot.capture or self.mapping is not None
                    or self.performer is not None or self._review_frames
                    or self.recorder.state in (RecorderState.ARMED,RecorderState.RECORDING))

    def _navigation_target(self, aim, units):
        if aim is None:
            return None
        from mathutils import Vector
        direction=rotate_vector(aim.rotation,(0,0,-1))
        maximum=20*units
        hit,location,normal,*_ = self.context.scene.ray_cast(
            self.context.evaluated_depsgraph_get(),Vector(aim.position),Vector(direction),distance=maximum)
        if hit:
            return tuple(location) if normal.z >= .5 else None
        # A miss may land on the navigation floor, never through obstructing geometry.
        state=self.context.window_manager.xr_session_state
        if direction[2] < -.05:
            distance=(state.navigation_location[2]-aim.position[2])/direction[2]
            if 0 < distance <= maximum:
                return tuple(a+distance*b for a,b in zip(aim.position,direction))
        return None

    def _navigate_view(self, native):
        if not hasattr(native,"navigation"):
            return False  # Older injected snapshots have no navigation observation.
        state=self.context.window_manager.xr_session_state
        settings=self.settings()
        primary=getattr(settings,"navigation_hand","RIGHT")
        aim=dict(native.aims).get(primary)
        inputs=native.navigation
        units=self.units*float(state.navigation_scale)
        locked=self.navigation_locked() or not getattr(settings,"navigation_enabled",True)
        target=None
        if not locked and not (inputs.menu_left or inputs.menu_right) and (inputs.right_y if primary=="RIGHT" else inputs.left_y)>.6:
            target=self._navigation_target(aim,units)
        result=self.navigation.step(inputs,Pose(tuple(state.navigation_location),tuple(state.navigation_rotation)),
            Pose(tuple(state.viewer_pose_location),tuple(state.viewer_pose_rotation)),
            {role:pose for role,key in (("LEFT","left_hand"),("RIGHT","right_hand"))
             if (pose:=dict(native.poses).get(key)) is not None},
            timestamp_ns=native.timestamp_ns,units=units,locked=locked,target=target,primary=primary,
            speed=getattr(settings,"navigation_speed",1.5),turn_degrees=int(getattr(settings,"navigation_turn","30")),aim=aim)
        self.navigation_feedback=result
        if result.changed:
            self.invalidate("Viewer navigation changed origin")
            state.navigation_location=result.pose.position
            state.navigation_rotation=result.pose.rotation
            self.origin_identity=self._origin()
            self.interaction.resume_session()
            self.status=result.status
        return result.changed or (result.busy and not (inputs.menu_left or inputs.menu_right))

    def tick(self):
        if not self.xr or self._closed:
            return False
        started = perf_counter()
        try:
            self.xr.navigation_locked = self.navigation_locked() or not getattr(self.settings(),"navigation_enabled",True)
            self.xr.navigation_primary = getattr(self.settings(),"navigation_hand","RIGHT")
            native = self.xr.poll()
            self.last_native = native
            if not native.running and native.reason.startswith("Waiting for native session startup"):
                if monotonic_ns() > self._startup_deadline_ns:
                    self.close()
                    self.status = "VR startup timed out: no headset/session. Keep PC VR connected and retry Enter VR."
                    return False
                self.status = native.reason
                return True
            if not native.running:
                self.invalidate(native.reason or "XR session stopped")
                self.close()
                return False
            try:
                origin = self._origin()
            except ValueError as error:
                self.invalidate(str(error))
                self.close()
                self.status = str(error)
                return False
            if self.origin_identity is None:
                # First live observation establishes the real origin, never a
                # guessed origin from an absent/pending Blender XR state.
                self.origin_identity = origin
                self.native_identity = (native.session,native.generation)
                self.last_serial = -1
                for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot"):
                    setattr(self.settings(),field,False)
                self.status = "VR running; hardware validity UNKNOWN"
            elif (native.session,native.generation) != self.native_identity or origin != self.origin_identity:
                self.navigation.reset()
                self.invalidate("Session or tracking origin changed")
                self.native_identity = (native.session,native.generation)
                self.last_serial = -1
                self.origin_identity = origin
                for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot"):
                    setattr(self.settings(),field,False)
                # Discard the first event batch after origin or device identity changes.
                self.last_serial = max((e.event_id[-1] for e in native.events),default=-1)
                if hasattr(self.xr,"reset_input"):
                    self.xr.reset_input()
            if self.studio:
                if self.renderer.failure:
                    self.close()
                    self.status = "Studio overlay failed. Session closed"
                    return False
                return self.studio.tick(self,native)
            navigating = self._navigate_view(native)
            if self._refresh_pending and not self.interaction.snapshot.capture:
                self.refresh()
                self.interaction.resume_session()
            self.observe_source_changes()
            poses = dict(native.poses)
            c = self.interaction.snapshot.capture
            active_role = self.capture_role if c else (self.calibrated_role if self.mapping is not None else self.role)
            if self.job and self.job.drag:
                active_role = self.job.owner
            hand = poses.get("left_hand" if active_role == "LEFT" else "right_hand")
            if self.job and self.job.drag and hand:
                self.job.sample(hand,self.units)
                if len(self.job.points) == 512:
                    self.status = "Cue full - release trigger, Apply or Cancel"
            if hand is None and (c is not None or self.mapping is not None or self.job):
                self.invalidate("Selected controller pose unavailable")
                c = None
            if c and hand and not self.precision:
                moved = free_grab(self.grab,hand)
                if c.operation == "Place":
                    p = place(c.initial_pose,moved.position)
                elif c.operation == "Aim":
                    target = compose(hand,Pose((0,0,-5*self.units))).position
                    try:
                        p = aim(c.initial_pose,target)
                    except ValueError:
                        p = c.preview_pose
                        self.status = "Aim target degenerate; last valid preview retained"
                else:
                    p = moved
                self.interaction.preview(c.token,p)
                self.preview = p
            if hand and self.mapping is not None and not self._review_frames:
                self.preview = compose(hand,self.mapping)
                if getattr(self,"object_preview",None) is not None:
                    self.object_preview.update(self.preview)
                if self.recorder.state == RecorderState.RECORDING and native.timestamp_ns-self.last_sample >= self.sample_period_ns:
                    current = self._current_identity()
                    observation = Observation("object",native.timestamp_ns,
                        RecordedPose(self.preview.position,self.preview.rotation),
                        validity=Validity.UNKNOWN,validity_provenance="Blender-public-XR-not-exposed")
                    self.recorder.append(self.recorder.token,observation,current)
                    self.last_sample = native.timestamp_ns
                    if self.mode == "CAMERA":
                        self._trajectory_points.append((native.timestamp_ns,self.preview.position))
                    if self.recorder.state == RecorderState.REVIEW:
                        self.status = "Review: " + self.recorder.stop_reason
            if self.performer and not self._review_frames:
                self._update_performer(native)
            if self._review_frames:
                self.replay_review(native.timestamp_ns)
            for event in (() if navigating else native.events):
                if (event.session,event.generation) != self.native_identity:
                    continue
                serial = event.event_id[-1]
                if serial <= self.last_serial:
                    continue
                self.last_serial = serial
                if event.edge == "PRESS":
                    self.interaction.released(self.interaction.snapshot.generation)
                try:
                    self.command(event.command,event.role,dict(native.menus).get(event.role),event.edge)
                except ValueError as error:
                    self.status = str(error)[:200]
                if self._closed:
                    return False
            state = self.context.window_manager.xr_session_state
            viewer = Pose(tuple(state.viewer_pose_location),tuple(state.viewer_pose_rotation))
            menu = tuple((role,("SET REFERENCE" if self.mode == "PUPPET" and entry.command == "PARK" else
                               "REFERENCE REPLAY" if self.mode == "PUPPET" and entry.command == "RESUME" else
                               "PUPPET CONTROL " + ("HEAD","LEFT HAND","RIGHT HAND")[entry.step_index] if self.mode == "PUPPET" and entry.command == "PRECISION" and entry.step_index is not None else entry.label)) for role,entry in native.menus)
            info = (self.mode,"Tracking validity UNKNOWN","Unqualified candidate")
            self.persistence.observe_blender_dirty(__import__("bpy").data.is_dirty)
            self.display = Display(self.status,self.operation,self.role,menu,self.preview,hand,viewer,
                max(1e-6,float(state.viewer_scale)),self.persistence.snapshot.status.value,info,
                self.picking.proxies if self.picking else ())
            if self.navigation_feedback:
                self.display=replace(self.display,
                    navigation_lines=self.navigation_feedback.beam,
                    navigation_target=self.navigation_feedback.target,
                    information=self.display.information+(self.navigation_feedback.status,))
            self.cache_feedback(native.timestamp_ns)
            if self.renderer:
                self.renderer.update(self.display,self.units)
        except Exception as exc:
            self.diagnostics.record("tick",perf_counter()-started,repr(exc))
            if self.studio:
                self.studio.reset(str(exc),True)
            self.status = str(exc)[:200]
            self.cancel()
        elapsed = perf_counter()-started
        self.diagnostics.record("tick",elapsed)
        if self.overload is None:
            self._measuring.append(elapsed)
            if len(self._measuring) == 120:
                measured = sorted(self._measuring)[113]
                entry = max(measured*4,1e-6)
                self.overload = OverloadMonitor(OverloadSettings(entry,entry*0.5,1.0,
                    self.native_identity[0],"120 native main-thread service observations; p95 x4"))
        else:
            result = self.overload.observe(elapsed,perf_counter())
            if result == "ENTER":
                self.invalidate("Measured service overload")
            elif result == "RECOVERED":
                self.interaction.resume_session()
                self.status = "Service recovered; fresh activation required"
        return not self._closed

    def _update_performer(self, native):
        from .tools.live_mocap import native_observations
        role_poses,observations = native_observations(native,self.units)
        self.performer.update(role_poses,observations,native.timestamp_ns,current_identity=self._current_identity())

    def close(self):
        self.studio = None
        self._closed = True
        self.navigation.reset()
        self.navigation_feedback = None
        keep = self.job if (self.job and self.job.kind=="POSES" and not self.job.drag
                            and all(self.job.poses)) else None
        if keep:
            self.job = None
        self.cancel()
        self.job = keep
        self.prepared = False
        if self.recorder.state == RecorderState.RECORDING:
            self.recorder.interrupt(self.recorder.token,monotonic_ns(),"XR exit")
        if self.performer and hasattr(self.performer,"stop_preview"):
            self.performer.close()
        if self.rig_preview is not None:
            self.rig_preview.close()
            self.rig_preview = None
        if getattr(self,"object_preview",None) is not None:
            self.object_preview.close()
            self.object_preview = None
        if self.renderer:
            self.renderer.stop()
            self.renderer = None
        if self.xr:
            stopped = self.xr.stop()
            self.last_native = stopped
            if stopped.running or stopped.reason.startswith("Cleanup requires retry"):
                self.status = stopped.reason
                raise RuntimeError("Native XR cleanup incomplete; use Exit VR again to retry: " + stopped.reason)
            self.xr = None
        if self._overlay_setting is not None:
            try:
                self.context.window_manager.xr_session_settings.show_custom_overlays = self._overlay_setting
            except (ReferenceError,AttributeError):
                pass
            self._overlay_setting = None
        self.status = "Exited VR; review and apply takes, then Save"
