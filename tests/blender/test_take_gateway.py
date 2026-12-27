import importlib.util
import json
from pathlib import Path
from dataclasses import replace
from fractions import Fraction
from uuid import uuid4
import bpy
from bvr_workspatial.blender_gateway import source_revision
from bvr_workspatial.capture import (
    CaptureIdentity,Channel,FrameRate,Gap,Observation,Pose,Take,Validity,
)
from bvr_workspatial.capture.passes import PassCompatibility,merge_reference_pass
from bvr_workspatial.capture.snapshot import SnapshotObservation,snapshot_take
from bvr_workspatial.capture import take_gateway


def fixture(context):
    path=Path(__file__).resolve().parents[2]/"fixtures/create_staging_scene.py"
    spec=importlib.util.spec_from_file_location("bvr_take_fixture",path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.create(context)


def existing_action(obj):
    action=bpy.data.actions.new("BVR Earlier Action "+uuid4().hex[:8])
    slot=action.slots.new("OBJECT",obj.name)
    layer=action.layers.new("Existing")
    strip=layer.strips.new(type="KEYFRAME")
    for index,value in enumerate(obj.location):
        assert strip.key_insert(slot,"location",index,float(value),1.0)
    anim=obj.animation_data_create()
    anim.action=action;anim.action_slot=slot
    return action.name,slot.identifier


def camera_take(obj, *, gap=False, unknown=False, started=0, start_frame=1):
    identity=CaptureIdentity(source_revision(obj),1,0,"software-only","cal-test","scene")
    channel=Channel("object",target_type="camera",reference_frame="scene",calibration_id="cal-test")
    validity=Validity.UNKNOWN if unknown else Validity.VALID
    rows=tuple(Observation("object",started+i*1_000_000_000,
               Pose((float(i),-3,1),(1,0,0,0)),validity,validity_provenance="software-fixture")
               for i in range(3))
    gaps=(Gap(started+1_000_000_000,started+1_000_000_000,"explicit-boundary"),) if gap else ()
    return Take(str(uuid4()),identity,(channel,),started,FrameRate(1),Fraction(start_frame),
                observations=rows,gaps=gaps)


def publish(context,obj,take,**kwargs):
    return take_gateway.publish_take(context,obj,take,mapping={"object":""},
               expected_revision=take.identity.source_revision,current_identity=take.identity,**kwargs)


def run(context):
    take_gateway.register()
    obj=fixture(context)["camera"]
    old_action,old_slot=existing_action(obj)
    context.view_layer.update()
    original_mode=obj.rotation_mode
    first=camera_take(obj)
    before_tracks=len(obj.animation_data.nla_tracks)
    result=publish(context,obj,first)
    assert result.applied,result.reason
    assert result.receipt
    assert obj.animation_data.action.name==old_action
    assert obj.animation_data.action_slot.identifier==old_slot
    assert obj.rotation_mode==original_mode
    assert len(obj.animation_data.nla_tracks)==before_tracks+1
    assert all(track.mute for track in obj.animation_data.nla_tracks)
    action=bpy.data.actions[result.action_names[0]]
    assert Take.from_json(action["bvr_take_json"])==first
    assert not publish(context,obj,first).applied
    second=camera_take(obj,gap=True)
    split=publish(context,obj,second)
    assert split.applied,split.reason
    assert len(split.action_names)==2
    assert {bpy.data.actions[name]["bvr_segment_index"] for name in split.action_names}=={0,1}
    third=camera_take(obj)
    before_actions=tuple(sorted(a.name for a in bpy.data.actions))
    before_tracks=tuple(t.name for t in obj.animation_data.nla_tracks)
    failure=publish(context,obj,third,fail_after_create=True)
    assert failure.status=="ROLLED_BACK",failure.reason
    assert tuple(sorted(a.name for a in bpy.data.actions))==before_actions
    assert tuple(t.name for t in obj.animation_data.nla_tracks)==before_tracks
    unknown=camera_take(obj,unknown=True)
    assert not publish(context,obj,unknown).applied
    accepted=publish(context,obj,unknown,allow_unknown=True)
    assert accepted.applied,accepted.reason
    current=camera_take(obj)
    snap=snapshot_take(current.channels,(SnapshotObservation(current.observations[0],current.identity),),
                       current.identity,starting_frame=10)
    posed=take_gateway.publish_snapshot(context,obj,snap,mapping={"object":""},
                  current_identity=snap.identity,expected_revision=snap.identity.source_revision)
    assert posed.applied,posed.reason
    assert obj.animation_data.action.name==old_action
    reference=camera_take(obj)
    replacement=camera_take(obj,started=10_000_000_000)
    replacement=replace(replacement,observations=tuple(
        replace(row,pose=Pose((row.pose.position[0]+20,-3,1),(1,0,0,0)))
        for row in replacement.observations))
    compatibility=PassCompatibility("camera-fixture","rest-fixture","object-map","rigid-v1")
    composite=merge_reference_pass(reference,replacement,("object",),
        reference_compatibility=compatibility,replacement_compatibility=compatibility)
    merged=take_gateway.publish_reference_pass(context,obj,composite,mapping={"object":""},
        current_identity=reference.identity,expected_revision=reference.identity.source_revision)
    assert merged.applied,merged.reason
    merged_action=bpy.data.actions[merged.action_names[0]]
    metadata=json.loads(merged_action["bvr_reference_pass_json"])
    assert Take.from_dict(metadata["reference_take"])==reference
    assert Take.from_dict(metadata["replacement_take"])==replacement
    assert metadata["merge_id"]==composite.merge_id
    assert metadata["selected_channel_ids"]==["object"]
    assert merged_action["bvr_take_id"]==composite.merge_id
    strip=merged_action.layers[0].strips[0]
    curve=next(curve for bag in strip.channelbags for curve in bag.fcurves
               if curve.data_path=="location" and curve.array_index==0)
    assert tuple((round(point.co.x,5),round(point.co.y,5)) for point in curve.keyframe_points)==(
        (1.0,20.0),(2.0,21.0),(3.0,22.0))
    assert not take_gateway.publish_reference_pass(context,obj,composite,mapping={"object":""},
        current_identity=reference.identity,expected_revision=reference.identity.source_revision).applied
    return {"reference_pass_original_clocks":True,"modern_actions":True,"prior_animation_preserved":True,"two_takes":True,
            "gap_segments_split":True,"rollback":True,"snapshot":True,
            "unknown_explicit_policy":True,"hardware_tested":False}
