"""Native-service six-point rehearsal, snapshots and bounded raw/solved takes."""
from dataclasses import asdict,replace
import json
from ..coordinates import Pose,compose,inverse
from ..mocap.bindings import REQUIRED_ROLES
from ..mocap.calibration import Calibration,CalibrationIdentity
from ..mocap.device_registry import DeviceRegistry,Validity as DeviceValidity,CaptureState
from ..mocap.live_solver import SixPointSolver,SolverSettings
from ..puppetry.rig_adapter import RigContract,rig_source_revision
from ..capture.schema import Channel,ChannelKind,CaptureIdentity,Observation,Pose as CapturePose,Validity
from ..capture.recorder import Recorder,RecorderState,CaptureLimits
from ..capture.snapshot import PoseSnapshotter,SnapshotObservation


class LiveMocapSession:
    def __init__(self,contract,registry,calibration,identity,*,preview=None,limits=None,
                 settings=SolverSettings(),frame_rate=None,starting_frame=1,allow_manual_unknown=False):
        if type(contract) is not RigContract or type(registry) is not DeviceRegistry or type(calibration) is not Calibration or type(identity) is not CaptureIdentity:
            raise ValueError("Admitted rig, registry, calibration and capture identity required")
        calibration.assert_complete_attachments()
        calibration.assert_current(CalibrationIdentity(registry.binding_identity,identity.reference_frame,contract.fingerprint))
        if identity.calibration_id!=calibration.fingerprint:
            raise ValueError("Take calibration identity must match the full calibration fingerprint")
        self.contract=contract;self.registry=registry;self.calibration=calibration;self.identity=identity
        self.preview=preview;self.solver=SixPointSolver(contract,settings);self.settings=settings
        self.recorder=Recorder();self.snapshotter=PoseSnapshotter()
        self.limits=limits or CaptureLimits(12000,60_000_000_000,16*1024*1024,64,512*1024*1024)
        self.frame_rate=frame_rate;self.starting_frame=starting_frame
        self.allow_manual_unknown=allow_manual_unknown
        self.channels=tuple(Channel("tracker:"+role,ChannelKind.RAW,"tracker","metres",
                                   reference_frame=identity.reference_frame,calibration_id=identity.calibration_id,
                                   provenance="native-tracker;binding:"+registry.profile.fingerprint)
                            for role in REQUIRED_ROLES)+tuple(
            Channel("bone:"+bone.name,ChannelKind.SOLVED,"rig-bone","rig-local-units",
                    reference_frame=identity.reference_frame,calibration_id=identity.calibration_id,
                    provenance="sixpoint-analytic-v1;matrix_basis;"+
                    ("measured-target" if bone.name in dict(contract.role_bones).values() else "inferred-IK/spine"))
            for bone in contract.bones)
        self.last_frame=None;self._last_rows=();self.suspended=False;self.reason=""

    def _current(self,identity=None):
        if identity is not None and identity!=self.identity:raise ValueError("Capture identity changed")
        if hasattr(self,"source_current") and self.source_current()!=self.identity.source_revision:
            raise ValueError("Source rig changed before preview/capture")
        self.calibration.assert_current(CalibrationIdentity(self.registry.binding_identity,
            self.identity.reference_frame,self.contract.fingerprint))
        if self.suspended:raise ValueError("Capture suspended; recalibrate/rearm a fresh session")

    def suspend(self,when,reason):
        when=max(when,self.last_frame.observation_ns if self.last_frame else 0,getattr(self,"_record_started_ns",0))
        if self.recorder.state is RecorderState.RECORDING:
            self.recorder.interrupt(self.recorder.token,when,reason)
        self.registry.invalidate(reason);self.suspended=True;self.reason=reason
        self._last_rows=()
        return self.recorder.take

    def update(self,role_poses_m,observations,observation_ns,current_identity=None):
        if type(observation_ns) is not int or observation_ns<0:raise ValueError("Monotonic host timestamp required")
        try:
            self.registry.update(observations,self.identity.session_generation)
            self._current(current_identity)
            if type(role_poses_m) is not dict or set(role_poses_m)!=set(REQUIRED_ROLES) or any(type(p) is not Pose for p in role_poses_m.values()):
                raise ValueError("Complete fresh measured six-point pose dictionary required")
            if not self.registry.can_arm(self.allow_manual_unknown):
                raise ValueError("Required roles are missing, unconfirmed, lost or UNKNOWN in strict mode")
            rig_poses={role:self.calibration.target_in_rig(role,role_poses_m[role],identity=self.calibration.identity)
                       for role in REQUIRED_ROLES}
            frame=self.solver.solve(rig_poses,binding_identity=self.registry.binding_identity,
                                    calibration_id=self.calibration.fingerprint,observation_ns=observation_ns)
            if self.preview:self.preview.update(frame)
            rows=[]
            for role in REQUIRED_ROLES:
                resolved=self.registry.roles[role].observation
                validity=Validity.VALID if resolved.validity is DeviceValidity.VALID else Validity.UNKNOWN
                p=role_poses_m[role]
                rows.append(Observation("tracker:"+role,observation_ns,CapturePose(p.position,p.rotation),validity,
                                        validity_provenance="native-device:"+resolved.validity.value))
            solved_validity=Validity.VALID if all(r.validity is Validity.VALID for r in rows) else Validity.UNKNOWN
            classifications=dict(frame.classifications)
            for name,p in frame.basis_poses:
                rows.append(Observation("bone:"+name,observation_ns,CapturePose(p.position,p.rotation),solved_validity,
                                        validity_provenance="solver:"+classifications[name]))
            self.last_frame=frame;self._last_rows=tuple(rows)
            if self.recorder.state is RecorderState.RECORDING:
                # Admit a whole host update before append; never retain half a rig frame.
                self.recorder.append_batch(self.recorder.token,tuple(rows),self.identity)
            return frame
        except (ValueError,RuntimeError) as error:
            # A failed/stale update never reuses old observations as measured input.
            self.suspend(observation_ns,str(error))
            raise

    def release_activation(self):
        return self.registry.arm(calibration_valid=True,calibration_binding_identity=self.registry.binding_identity,
                                 activation_pressed=False,allow_manual_unknown=self.allow_manual_unknown)

    def _filters(self):
        return (("solver_profile","sixpoint-analytic-v1"),("binding_profile",self.registry.profile.to_json()),
                ("calibration",self.calibration.to_json()),("solver_settings",json.dumps(asdict(self.settings),sort_keys=True)))

    def arm(self,activation_pressed=True):
        self._current()
        if not self._last_rows:raise ValueError("Rehearse a complete current frame before arming")
        accepted=self.registry.arm(calibration_valid=True,calibration_binding_identity=self.calibration.identity.binding_identity,
                                  activation_pressed=activation_pressed,allow_manual_unknown=self.allow_manual_unknown)
        if not accepted:return False
        filters=self._filters()
        return self.recorder.arm(self.channels,self.identity,self.limits,frame_rate=self.frame_rate,
                                 starting_frame=self.starting_frame,filters=filters)

    def start(self,observation_ns):
        self._current()
        if self.registry.capture_state is not CaptureState.ARMED:raise ValueError("Fresh explicit Arm required")
        self.recorder.start(self.recorder.token,observation_ns,self.identity)
        self._record_started_ns=observation_ns
        return self.recorder.token

    def stop(self):
        self._current()
        return self.recorder.stop(self.recorder.token)

    def discard(self):
        return self.recorder.discard(self.recorder.token)

    @property
    def review(self):
        return self.recorder.take

    def snap_pose(self,command_token):
        self._current()
        if not self._last_rows:raise ValueError("Rehearse a complete current frame before Snap Pose")
        take=self.snapshotter.snapshot(command_token,self.channels,
            tuple(SnapshotObservation(row,self.identity) for row in self._last_rows),
            self.identity,frame_rate=self.frame_rate,starting_frame=self.starting_frame)
        take=replace(take,filters=take.filters+self._filters())
        self.recorder.adopt_snapshot(take)
        return take

    @property
    def publication_mapping(self):
        return {"bone:"+bone.name:bone.name for bone in self.contract.bones}

    def stop_preview(self):
        if self.preview:self.preview.close()

    def invalidate(self,reason):
        when=self.last_frame.observation_ns if self.last_frame else 0
        return self.suspend(when,reason)

    def close(self):
        if self.recorder.state is RecorderState.RECORDING:
            self.suspend(self.last_frame.observation_ns,"explicit-session-close")
        if self.preview:self.preview.close()



def native_observations(snapshot,scene_units_per_meter):
    """Convert Blender scene-unit RNA poses into metres once; validity remains UNKNOWN."""
    import math
    from ..native_xr import NativeSnapshot
    from ..mocap.device_registry import DeviceObservation
    if type(snapshot) is not NativeSnapshot or not snapshot.running:
        raise ValueError("An active native update is required")
    if not math.isfinite(scene_units_per_meter) or scene_units_per_meter<=0:
        raise ValueError("Positive scene-unit/metre factor required")
    if len(snapshot.poses)>len(REQUIRED_ROLES):
        raise ValueError("Native role capacity exceeded")
    metric={};observations=[]
    for role,pose in snapshot.poses:
        if role not in REQUIRED_ROLES or role in metric or type(pose) is not Pose:
            raise ValueError("Distinct known native role poses required")
        metric[role]=Pose(tuple(v/scene_units_per_meter for v in pose.position),pose.rotation)
        observations.append(DeviceObservation("native:"+snapshot.session+":"+role,"native:"+role,
            snapshot.generation,None,DeviceValidity.UNKNOWN,True,frozenset({"pose","validity-unknown"}),
            snapshot.timestamp_ns/1_000_000_000,None))
    return metric,tuple(observations)


class NativePuppetSession:
    """Either controller drives any explicitly admitted role control in channel passes."""
    def __init__(self,source,contract,snapshot,origin_identity,units,role,preview,allow_manual_unknown):
        from dataclasses import dataclass
        from ..puppetry.mapping import MappingIdentity,TargetMapping
        from ..puppetry.rig_adapter import native_pose
        from .puppet import PuppetSession
        import hashlib
        if not allow_manual_unknown:
            raise ValueError("Native validity is UNKNOWN; explicit limited manual-stop mode required")
        selected="left_hand" if role=="LEFT" else "right_hand" if role=="RIGHT" else None
        poses,_=native_observations(snapshot,units)
        if selected not in poses:raise ValueError("Selected controller is unavailable")
        mapping_id=MappingIdentity(snapshot.session+":"+str(snapshot.generation),origin_identity,
                                   contract.fingerprint,"native-controller-v1")
        world=native_pose(source.matrix_world);scale=float(source.scale[0])
        controller_world=Pose(tuple(v*units for v in poses[selected].position),poses[selected].rotation)
        mappings=[]
        for body_role,bone_name in contract.role_bones:
            bone=contract.by_name[bone_name]
            parent=contract.by_name[bone.parent] if bone.parent else None
            parent_rest=parent.rest_pose if parent else Pose()
            parent_world=compose(world,Pose(tuple(v*scale for v in parent_rest.position),parent_rest.rotation))
            target_world=compose(world,Pose(tuple(v*scale for v in bone.head),bone.rest_pose.rotation))
            rest_relative=compose(inverse(parent_rest),bone.rest_pose)
            mappings.append(TargetMapping.capture(mapping_id,selected,bone_name,controller_world,target_world,
                                          parent_world,(scale,scale,scale),rest_relative))
        calibration_id=hashlib.sha256(repr(tuple(mappings)).encode()).hexdigest()
        @dataclass(frozen=True)
        class PuppetCalibration:
            fingerprint:str
        self.calibration=PuppetCalibration(calibration_id)
        self.identity=CaptureIdentity(rig_source_revision(source,contract),snapshot.generation,0,
                                      snapshot.session,calibration_id,origin_identity)
        self.source=source;self.contract=contract;self.units=units
        import bpy
        from fractions import Fraction
        from ..capture.schema import FrameRate
        scene=bpy.context.scene
        self.session=PuppetSession(tuple(mappings),self.identity,preview=preview,contract=contract,
            frame_rate=FrameRate(scene.render.fps,Fraction(str(scene.render.fps_base))),
            starting_frame=scene.frame_current)
        self.session.select_channels(("bone:"+selected,))
        def parent_resolver(control,basis):
            parent=contract.by_name[control].parent
            armature=dict(contract.armature_from_basis(tuple(basis.items())))
            local=armature[parent] if parent else Pose()
            return compose(world,Pose(tuple(v*scale for v in local.position),local.rotation))
        self.session.parent_world_resolver=parent_resolver
        self.recorder=self.session.recorder
        self.publication_mapping={"bone:"+name:name for role,name in contract.role_bones}
        self._held=False
        self.update(poses,(),snapshot.timestamp_ns)

    def update(self,poses,observations,when,current_identity=None):
        if rig_source_revision(self.source,self.contract)!=self.identity.source_revision or (current_identity is not None and current_identity!=self.identity):
            self.invalidate("Source rig or capture identity changed")
            raise ValueError("Source rig or capture identity changed")
        scene={role:Pose(tuple(v*self.units for v in p.position),p.rotation) for role,p in poses.items()
               if role in ("left_hand","right_hand")}
        return self.session.update(scene,when,validity=Validity.UNKNOWN)

    def select_channels(self,channel_ids):return self.session.select_channels(channel_ids)
    def select_control(self,name):
        name="root" if name=="waist" else name
        return self.select_channels(("bone:"+name,))
    def set_reference(self,take):return self.session.set_reference(take)
    def select_reference(self,take=None):return self.set_reference(take or self.recorder.take)
    def merge_reference(self,reference,replacement):
        return self.session.review_pass(reference,replacement,self.session.selected_channels)
    def resume_reference(self,when):return self.session.resume_reference(when)
    def release_activation(self):self._held=False;return False
    def arm(self):
        if self._held:return False
        self._held=True
        return self.session.arm()
    def start(self,when):return self.session.start(when)
    def stop(self):return self.session.stop()
    def discard(self):return self.session.discard()
    @property
    def review(self):return self.session.review
    def snap_pose(self,command_token):return self.session.snap_pose(command_token)
    def stop_preview(self):
        if self.session.preview:self.session.preview.close()
    def invalidate(self,reason):
        self._held=True
        return self.session.suspend(max(0,self.session._last_ns),reason)
    def close(self):self.session.close()


def create_native_session(source,contract,native_snapshot,origin_identity,scene_units_per_meter,
                          mode,role,allow_manual_unknown,*,preview=None):
    """Calibrate current native poses against explicit neutral reference bone poses.

    All physical role correspondences must be confirmed by the root UI before
    this trusted call. The resulting unknown-ID registry requires confirmation
    again on session/reconnection; this does not establish physical validity.
    """
    from ..mocap.bindings import Binding,BindingProfile
    from ..mocap.calibration import neutral_attachment_offset
    from ..puppetry.rig_adapter import native_pose
    from ..puppetry.preview import prepare_rig_preview
    from ..coordinates import compose,inverse
    import bpy
    from fractions import Fraction
    from ..capture.schema import FrameRate
    if mode not in ("PUPPET","MOCAP"):raise ValueError("Expected PUPPET or MOCAP mode")
    if not allow_manual_unknown:
        raise ValueError("Native validity is UNKNOWN; explicit limited manual-stop mode required")
    poses,observations=native_observations(native_snapshot,scene_units_per_meter)
    needed=set(REQUIRED_ROLES) if mode=="MOCAP" else {"left_hand" if role=="LEFT" else "right_hand"}
    if not needed<=set(poses):raise ValueError("Required actual native role poses unavailable")
    state=bpy.context.window_manager.xr_session_state
    if preview is None and state and state.is_running(bpy.context):
        raise ValueError("A rig preview must be prepared before entering XR")
    preview=preview if preview is not None else prepare_rig_preview(source,contract)
    if preview.closed:raise ValueError("Prepared preview has been closed; prepare again outside XR")
    if mode=="PUPPET":
        return NativePuppetSession(source,contract,native_snapshot,origin_identity,
                                   scene_units_per_meter,role,preview,allow_manual_unknown)
    if mode!="MOCAP":raise ValueError("Expected PUPPET or MOCAP mode")
    if not allow_manual_unknown:
        raise ValueError("Native validity is UNKNOWN; explicit limited manual-stop mode required")
    poses,observations=native_observations(native_snapshot,scene_units_per_meter)
    if set(poses)!=set(REQUIRED_ROLES):raise ValueError("Full body capture requires actual head/hands/waist/feet poses")
    profile=BindingProfile("native-sixpoint-v1",tuple(Binding(r,None,"native:"+r,False) for r in REQUIRED_ROLES))
    registry=DeviceRegistry(profile);registry.update(observations,native_snapshot.generation)
    for observed in observations:
        role=observed.runtime_role.removeprefix("native:")
        registry.confirm_unknown(role,observed.observation_key,native_snapshot.generation)
    world=native_pose(source.matrix_world)
    scale=tuple(source.scale)
    offsets=[]
    for body_role,bone_name in contract.role_bones:
        bone=contract.by_name[bone_name]
        desired_world=compose(world,Pose(tuple(v*scale[0] for v in bone.head),bone.rest_pose.rotation))
        desired_metric=Pose(tuple(v/scene_units_per_meter for v in desired_world.position),desired_world.rotation)
        offsets.append((body_role,neutral_attachment_offset(poses[body_role],desired_metric)))
    calibration=Calibration(CalibrationIdentity(registry.binding_identity,origin_identity,contract.fingerprint),
        Pose(),world,scene_units_per_meter,scale,tuple(offsets),
        performer_dimensions_m=(
            ("fixture_bone_span", (max(b.tail[2] for b in contract.bones)-min(b.head[2] for b in contract.bones))*scale[0]/scene_units_per_meter),
            ("fixture_leg_length",(contract.by_name["left_thigh"].length+contract.by_name["left_shin"].length)*scale[0]/scene_units_per_meter)))
    identity=CaptureIdentity(rig_source_revision(source,contract),native_snapshot.generation,0,
                             native_snapshot.session,calibration.fingerprint,origin_identity)
    scene=bpy.context.scene
    session=LiveMocapSession(contract,registry,calibration,identity,preview=preview,
        allow_manual_unknown=allow_manual_unknown,
        frame_rate=FrameRate(scene.render.fps,Fraction(str(scene.render.fps_base))),
        starting_frame=scene.frame_current)
    session.source_current=lambda:rig_source_revision(source,contract)
    session.update(poses,observations,native_snapshot.timestamp_ns)
    return session
