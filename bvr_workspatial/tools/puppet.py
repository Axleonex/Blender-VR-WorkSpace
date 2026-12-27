"""Controller-driven object/rig rehearsal and either-controller channel passes."""
from uuid import uuid4
from dataclasses import replace,asdict
import json
from bisect import bisect_left
from fractions import Fraction
from ..capture.resample import resample_take,_slerp
from ..capture.schema import Take
from ..coordinates import Pose
from ..puppetry.mapping import TargetMapping,MappingIdentity
from ..puppetry.retarget import review_selected_pass
from ..capture.schema import Channel,ChannelKind,CaptureIdentity,Observation,Pose as CapturePose,Validity
from ..capture.recorder import Recorder,RecorderState,CaptureLimits
from ..capture.snapshot import PoseSnapshotter,SnapshotObservation


class PuppetSession:
    def __init__(self,mappings,identity,*,preview=None,contract=None,limits=None,
                 frame_rate=None,starting_frame=1):
        mappings=tuple(mappings)
        if not mappings or len(mappings)>32 or any(type(m) is not TargetMapping for m in mappings):
            raise ValueError("Bounded typed prepared puppet mappings required")
        if type(identity) is not CaptureIdentity:
            raise ValueError("Typed take identity required")
        if len({m.control_identity for m in mappings})!=len(mappings):
            raise ValueError("Distinct target controls required")
        if len({m.identity for m in mappings})!=1:
            raise ValueError("Mappings cannot mix session/origin/rig/profile identities")
        if contract is not None and any(m.control_identity not in contract.by_name for m in mappings):
            raise ValueError("Unadmitted rig control")
        self.mappings=mappings;self.identity=identity;self.mapping_identity=mappings[0].identity
        self.preview=preview;self.contract=contract
        self.channels=tuple(Channel(("bone:"+m.control_identity if contract else "object:"+m.control_identity),
                                   ChannelKind.SOLVED,"rig-bone" if contract else "object","rig-local-units" if contract else "scene-units",
                                   reference_frame=identity.reference_frame,calibration_id=identity.calibration_id,
                                   provenance="controller-mapping;matrix_basis;measured-target") for m in mappings)
        self.recorder=Recorder();self.snapshotter=PoseSnapshotter()
        self.limits=limits or CaptureLimits(12000,60_000_000_000,16*1024*1024,64,512*1024*1024)
        self.frame_rate=frame_rate;self.starting_frame=starting_frame;self.last_rows=()
        self.selected_channels=tuple(c.channel_id for c in self.channels)
        self.suspended=False;self._last_ns=-1
        self.reference_take=None;self._reference_cache={};self._reference_start_ns=None
        self.reference_playing=False
        self._preview_basis={b.name:Pose() for b in contract.bones} if contract else {}

    def select_channels(self,channel_ids):
        if self.recorder.state in (RecorderState.ARMED,RecorderState.RECORDING):
            raise ValueError("Channel selection cannot change during an armed pass")
        values=tuple(channel_ids)
        if not values or len(set(values))!=len(values) or not set(values)<=set(c.channel_id for c in self.channels):
            raise ValueError("Select admitted distinct pass channels")
        self.selected_channels=values
        self.last_rows=()

    def set_reference(self,take):
        if self.recorder.state in (RecorderState.ARMED,RecorderState.RECORDING):
            raise ValueError("Reference selection cannot change during an armed pass")
        if type(take) is not Take or take.identity!=self.identity or take.channels!=self.channels:
            raise ValueError("Reference must be the same admitted rig/session/calibration channel set")
        # All original raw observations and clocks remain in the immutable Take.
        copied=Take.from_json(take.to_json())
        keys=resample_take(copied,max_output_samples=24000)
        cache={}
        for key in keys:
            relative=(key.frame-copied.starting_frame)/copied.frame_rate.frames_per_second*1_000_000_000
            cache.setdefault(key.channel_id,[]).append((relative,Pose(key.pose.position,key.pose.rotation),key.segment_index))
        self.reference_take=copied
        self._reference_cache={cid:tuple(rows) for cid,rows in cache.items()}
        self._reference_start_ns=None
        return copied

    def reference_preview(self,observation_ns):
        if not self._reference_cache or self._reference_start_ns is None:return ()
        relative=Fraction(observation_ns-self._reference_start_ns)
        output=[]
        for channel,keys in self._reference_cache.items():
            if channel in self.selected_channels or not channel.startswith("bone:"):continue
            times=tuple(row[0] for row in keys)
            index=bisect_left(times,relative)
            if index<len(keys) and times[index]==relative:
                pose=keys[index][1]
            elif 0<index<len(keys):
                left,right=keys[index-1],keys[index]
                if left[2]!=right[2]:continue
                ratio=float((relative-left[0])/(right[0]-left[0]))
                pose=Pose(tuple(a+ratio*(b-a) for a,b in zip(left[1].position,right[1].position)),
                          _slerp(left[1].rotation,right[1].rotation,ratio))
            else:continue
            output.append((channel.removeprefix("bone:"),pose))
        self.reference_playing=bool(output)
        return tuple(output)

    def resume_reference(self,when):
        if type(when) is not int or when<0 or not self.reference_take:
            raise ValueError("Prepared reference and host timestamp required")
        self._reference_start_ns=when
        return True

    def update(self,controller_poses,observation_ns,*,mapping_identity=None,validity=Validity.UNKNOWN):
        if self.suspended:raise ValueError("Puppet session is suspended")
        if type(observation_ns) is not int or observation_ns<=self._last_ns:
            raise ValueError("Fresh monotonic host update required")
        if mapping_identity is not None and mapping_identity!=self.mapping_identity:
            self.suspend(observation_ns,"puppet-mapping-changed")
            raise ValueError("Puppet mapping changed")
        if type(controller_poses) is not dict or len(controller_poses)>2 or any(type(p) is not Pose for p in controller_poses.values()):
            raise ValueError("At most two typed controller roles required")
        validity=Validity(validity)
        if validity is Validity.INVALID:
            self.suspend(observation_ns,"controller-invalid")
            raise ValueError("Invalid controller observation")
        rows=[];basis=list(self.reference_preview(observation_ns))
        self._preview_basis.update(basis)
        try:
            for m,c in zip(self.mappings,self.channels):
                if c.channel_id not in self.selected_channels:continue
                if m.observed_role not in controller_poses:raise ValueError("Selected controller role missing")
                active=m
                if hasattr(self,"parent_world_resolver"):
                    active=replace(m,parent_to_world=self.parent_world_resolver(m.control_identity,self._preview_basis))
                p=(active.rest_delta(controller_poses[m.observed_role],identity=self.mapping_identity) if self.contract else
                   active.target_local(controller_poses[m.observed_role],identity=self.mapping_identity))
                rows.append(Observation(c.channel_id,observation_ns,CapturePose(p.position,p.rotation),validity,
                                        validity_provenance="controller:"+validity.value))
                basis.append((m.control_identity,p))
                self._preview_basis[m.control_identity]=p
            if self.preview:
                if self.contract:self.preview.update_basis(basis)
                elif len(basis)==1:self.preview.update(basis[0][1])
                else:raise ValueError("Object puppet preview requires a single target")
            self.last_rows=tuple(rows);self._last_ns=observation_ns
            if self.recorder.state is RecorderState.RECORDING:
                self.recorder.append_batch(self.recorder.token,tuple(rows),self.identity)
            return tuple(basis)
        except (ValueError,RuntimeError) as error:
            self.suspend(observation_ns,str(error));raise

    def _filters(self):
        return (("mapping_identity",repr(self.mapping_identity)),("mapping_schema","1"),
                ("mapping_profile",json.dumps([asdict(m) for m in self.mappings],sort_keys=True)),
                ("solver_profile","controller-mapping-v1"))

    def arm(self):
        if self.suspended or not self.last_rows:raise ValueError("Current rehearsal frame required")
        return self.recorder.arm(self.channels,self.identity,self.limits,
                                 active_channel_ids=self.selected_channels,frame_rate=self.frame_rate,
                                 starting_frame=self.starting_frame,
                                 filters=self._filters())

    def start(self,observation_ns):
        if self.suspended:raise ValueError("Fresh session required after interruption")
        self.recorder.start(self.recorder.token,observation_ns,self.identity)
        self._record_started_ns=observation_ns
        if self.reference_take:self._reference_start_ns=observation_ns
        return self.recorder.token

    def stop(self):return self.recorder.stop(self.recorder.token)
    def discard(self):return self.recorder.discard(self.recorder.token)
    @property
    def review(self):return self.recorder.take

    def snap_pose(self,command_token):
        if self.suspended or not self.last_rows:raise ValueError("Current rehearsal frame required")
        channels=tuple(c for c in self.channels if c.channel_id in self.selected_channels)
        take=self.snapshotter.snapshot(command_token,channels,
            tuple(SnapshotObservation(row,self.identity) for row in self.last_rows),self.identity,
            frame_rate=self.frame_rate,starting_frame=self.starting_frame)
        take=replace(take,filters=take.filters+self._filters())
        self.recorder.adopt_snapshot(take)
        return take

    def suspend(self,when,reason):
        when=max(when,self._last_ns,getattr(self,"_record_started_ns",0))
        if self.recorder.state is RecorderState.RECORDING:self.recorder.interrupt(self.recorder.token,when,reason)
        self.suspended=True;self.last_rows=()

    def review_pass(self,reference,replacement,selected_channels,*,solver_profile_id="controller-mapping-v1"):
        if self.contract is None:raise ValueError("Rig pass compatibility requires an admitted rig")
        return review_selected_pass(reference,replacement,selected_channels,self.contract,
                                    mapping_id=repr(self.mapping_identity),solver_profile_id=solver_profile_id)

    def close(self):
        if self.recorder.state is RecorderState.RECORDING:self.suspend(self._last_ns,"explicit-session-close")
        if self.preview:self.preview.close()
