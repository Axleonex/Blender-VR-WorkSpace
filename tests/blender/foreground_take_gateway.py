"""Actual take undo and save/reopen with source-preserving Action links."""
import importlib.util
import json
from pathlib import Path
import tempfile
import bpy
from bvr_workspatial.capture import Take
from bvr_workspatial.capture.passes import PassCompatibility,merge_reference_pass
from bvr_workspatial.capture import take_gateway


def run(context):
    if bpy.app.background:
        raise RuntimeError("Foreground Blender required for actual Undo")
    path=Path(__file__).with_name("test_take_gateway.py")
    spec=importlib.util.spec_from_file_location("bvr_take_undo_helpers",path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    obj=module.fixture(context)["camera"]
    name=obj.name
    previous_action,previous_slot=module.existing_action(obj)
    context.view_layer.update()
    previous_tracks=tuple(t.name for t in obj.animation_data.nla_tracks)
    before_actions=tuple(sorted(a.name for a in bpy.data.actions))
    bpy.ops.ed.undo_push(message="BVR take baseline")
    take=module.camera_take(obj)
    result=module.publish(context,obj,take)
    assert result.applied,result.reason
    assert bpy.ops.ed.undo()=={"FINISHED"}
    obj=bpy.context.scene.objects[name]
    assert obj.animation_data.action.name==previous_action
    assert obj.animation_data.action_slot.identifier==previous_slot
    assert tuple(t.name for t in obj.animation_data.nla_tracks)==previous_tracks
    assert tuple(sorted(a.name for a in bpy.data.actions))==before_actions
    # Fresh take after Undo; old publication authority stays consumed.
    take=module.camera_take(obj,gap=True,start_frame=11)
    saved=module.publish(bpy.context,obj,take)
    assert saved.applied,saved.reason
    new_actions=saved.action_names
    reference=module.camera_take(obj,start_frame=20)
    replacement=module.camera_take(obj,start_frame=20,started=10_000_000_000)
    compatibility=PassCompatibility("camera-fixture","rest-fixture","object-map","rigid-v1")
    composite=merge_reference_pass(reference,replacement,("object",),
        reference_compatibility=compatibility,replacement_compatibility=compatibility)
    before_reference_actions=tuple(sorted(a.name for a in bpy.data.actions))
    before_reference_tracks=tuple(t.name for t in obj.animation_data.nla_tracks)
    merged=take_gateway.publish_reference_pass(bpy.context,obj,composite,mapping={"object":""},
        current_identity=reference.identity,expected_revision=reference.identity.source_revision)
    assert merged.applied,merged.reason
    assert bpy.ops.ed.undo()=={"FINISHED"}
    obj=bpy.context.scene.objects[name]
    assert tuple(sorted(a.name for a in bpy.data.actions))==before_reference_actions
    assert tuple(t.name for t in obj.animation_data.nla_tracks)==before_reference_tracks
    composite=merge_reference_pass(reference,replacement,("object",),
        reference_compatibility=compatibility,replacement_compatibility=compatibility)
    merged=take_gateway.publish_reference_pass(bpy.context,obj,composite,mapping={"object":""},
        current_identity=reference.identity,expected_revision=reference.identity.source_revision)
    assert merged.applied,merged.reason
    reference_action=merged.action_names[0]
    with tempfile.TemporaryDirectory(prefix="bvr-take-save-") as temporary:
        blend=Path(temporary)/"capture.blend"
        assert bpy.ops.wm.save_as_mainfile(filepath=str(blend))=={"FINISHED"}
        assert blend.is_file()
        assert bpy.ops.wm.open_mainfile(filepath=str(blend))=={"FINISHED"}
        obj=bpy.context.scene.objects[name]
        assert obj.animation_data.action.name==previous_action
        assert obj.animation_data.action_slot.identifier==previous_slot
        assert all(action in bpy.data.actions for action in new_actions)
        payload=bpy.data.actions[new_actions[0]]["bvr_take_json"]
        assert Take.from_json(payload)==take
        metadata=json.loads(bpy.data.actions[reference_action]["bvr_reference_pass_json"])
        assert Take.from_dict(metadata["reference_take"])==reference
        assert Take.from_dict(metadata["replacement_take"])==replacement
        assert not take_gateway.publish_reference_pass(bpy.context,obj,composite,mapping={"object":""},
            current_identity=reference.identity,expected_revision=reference.identity.source_revision).applied
        duplicate=module.publish(bpy.context,obj,take)
        assert not duplicate.applied
    rig_results=_rig_foreground(bpy.context)
    return {**rig_results,"reference_pass_undo_and_raw_persistence":True,"one_operation_undo":True,"save_reopen":True,
            "raw_take_persisted":True,"duplicate_after_reopen_rejected":True,"hardware_tested":False}


def _rig_take(obj,contract):
    from fractions import Fraction
    from uuid import uuid4
    from bvr_workspatial.capture import CaptureIdentity,Channel,ChannelKind,FrameRate,Observation,Pose,Validity
    from bvr_workspatial.puppetry.rig_adapter import rig_source_revision
    identity=CaptureIdentity(rig_source_revision(obj,contract),3,0,
        "synthetic-desktop-rig","software-rig-cal","rig-basis")
    channels=tuple(Channel("bone:"+bone.name,kind=ChannelKind.SOLVED,
        target_type="rig-bone",units="rig-local-units",reference_frame="rig-basis",
        calibration_id="software-rig-cal",provenance="synthetic-solved-basis")
        for bone in contract.bones)+(Channel("tracker:head",kind=ChannelKind.RAW,
        target_type="tracker",units="metres",reference_frame="rig-basis",
        calibration_id="software-rig-cal",provenance="synthetic-raw"),)
    rows=[]
    for sample in range(3):
        for bone in contract.bones:
            rows.append(Observation("bone:"+bone.name,sample*1_000_000_000,
                Pose((.02*sample,0,0),(1,0,0,0)),Validity.VALID,
                validity_provenance="synthetic-fixture"))
        rows.append(Observation("tracker:head",sample*1_000_000_000,
            Pose((.01*sample,0,1.7),(1,0,0,0)),Validity.VALID,
            validity_provenance="synthetic-fixture"))
    return Take(str(uuid4()),identity,channels,0,FrameRate(30,Fraction(1001,1000)),
        Fraction(11),tuple(rows),filters=(("solver_profile","software-rig-basis-v1"),))


def _view3d_context():
    # Always discover fresh RNA context after file open/Undo. Never retain an
    # editor override across a load operation.
    context=bpy.context
    window=next((window for window in context.window_manager.windows
                 if any(area.type=="VIEW_3D" for area in window.screen.areas)),None)
    assert window is not None,"Actual VIEW_3D context required"
    area=next(area for area in window.screen.areas if area.type=="VIEW_3D")
    region=next(region for region in area.regions if region.type=="WINDOW")
    return context.temp_override(window=window,area=area,region=region)


def _rig_foreground(context):
    from bvr_workspatial.puppetry.rig_adapter import create_reference_rig,admit_rig,rig_source_revision
    from uuid import uuid4
    # Reopened files run from a timer with no inherited editor context.
    # The admitted fixture helper requires a real 3D View selection context.
    with _view3d_context():
        rig=create_reference_rig(bpy.context,name="BVR Rig Undo "+uuid4().hex[:8])
    name=rig.name
    contract=admit_rig(rig)
    earlier=bpy.data.actions.new("BVR Earlier Rig "+uuid4().hex[:8])
    slot=earlier.slots.new("OBJECT",rig.name)
    layer=earlier.layers.new("Earlier Rig")
    strip=layer.strips.new(type="KEYFRAME")
    path=rig.pose.bones["head"].path_from_id("location")
    assert strip.key_insert(slot,path,0,0.0,1.0)
    assert strip.key_insert(slot,path,0,0.0,2.0)
    anim=rig.animation_data_create();anim.action=earlier;anim.action_slot=slot
    context.view_layer.update()
    earlier_name,earlier_slot=earlier.name,slot.identifier
    mapping={"bone:"+bone.name:bone.name for bone in contract.bones}
    reviewed=_rig_take(rig,contract)
    pointer=earlier.as_pointer()
    curve=strip.channelbag(slot).fcurves[0]
    curve.keyframe_points[0].co[1]=.125
    context.view_layer.update()
    assert earlier.as_pointer()==pointer
    edited_revision=rig_source_revision(rig,contract)
    assert edited_revision!=reviewed.identity.source_revision
    before_reject=(tuple(sorted(a.name for a in bpy.data.actions)),tuple(t.name for t in anim.nla_tracks))
    stale=take_gateway.publish_take(context,rig,reviewed,mapping=mapping,
        current_identity=reviewed.identity,expected_revision=reviewed.identity.source_revision)
    assert not stale.applied and "revision" in stale.reason.lower(),stale
    assert rig_source_revision(rig,contract)==edited_revision
    assert before_reject==(tuple(sorted(a.name for a in bpy.data.actions)),tuple(t.name for t in anim.nla_tracks))
    before_pose=tuple((bone.name,tuple(tuple(row) for row in rig.pose.bones[bone.name].matrix_basis))
                      for bone in contract.bones)
    before_actions=tuple(sorted(a.name for a in bpy.data.actions))
    before_tracks=tuple(t.name for t in anim.nla_tracks)
    with _view3d_context():
        bpy.ops.ed.undo_push(message="BVR admitted rig baseline")
    take=_rig_take(rig,contract)
    published=take_gateway.publish_take(context,rig,take,mapping=mapping,
        current_identity=take.identity,expected_revision=take.identity.source_revision)
    assert published.applied,published.reason
    assert len(published.action_names)==len(contract.bones)
    assert all(t.mute for t in rig.animation_data.nla_tracks)
    assert rig.animation_data.action.name==earlier_name
    assert rig.animation_data.action_slot.identifier==earlier_slot
    assert tuple((bone.name,tuple(tuple(row) for row in rig.pose.bones[bone.name].matrix_basis))
                 for bone in contract.bones)==before_pose
    with _view3d_context():
        assert bpy.ops.ed.undo()=={"FINISHED"}
    rig=bpy.context.scene.objects[name]
    assert rig.animation_data.action.name==earlier_name
    assert rig.animation_data.action_slot.identifier==earlier_slot
    assert tuple(sorted(a.name for a in bpy.data.actions))==before_actions
    assert tuple(t.name for t in rig.animation_data.nla_tracks)==before_tracks
    assert tuple((bone.name,tuple(tuple(row) for row in rig.pose.bones[bone.name].matrix_basis))
                 for bone in contract.bones)==before_pose
    take=_rig_take(rig,contract)
    saved=take_gateway.publish_take(bpy.context,rig,take,mapping=mapping,
        current_identity=take.identity,expected_revision=take.identity.source_revision)
    assert saved.applied,saved.reason
    actions=saved.action_names
    with tempfile.TemporaryDirectory(prefix="bvr-rig-take-save-") as temporary:
        blend=Path(temporary)/"rig_capture.blend"
        assert bpy.ops.wm.save_as_mainfile(filepath=str(blend))=={"FINISHED"}
        assert blend.is_file()
        assert bpy.ops.wm.open_mainfile(filepath=str(blend))=={"FINISHED"}
        rig=bpy.context.scene.objects[name]
        contract=admit_rig(rig)
        assert rig.animation_data.action.name==earlier_name
        assert rig.animation_data.action_slot.identifier==earlier_slot
        assert all(name in bpy.data.actions for name in actions)
        assert Take.from_json(bpy.data.actions[actions[0]]["bvr_take_json"])==take
        assert len([row for row in take.observations if row.channel_id.startswith("tracker:")])==3
        assert {bpy.data.actions[action]["bvr_channel_id"] for action in actions}==set(mapping)
        for action_name in actions:
            action=bpy.data.actions[action_name]
            assert action.slots[0].target_id_type=="OBJECT"
            assert all(curve.data_path.startswith("pose.bones[")
                for layer in action.layers for strip in layer.strips
                for bag in strip.channelbags for curve in bag.fcurves)
        assert tuple((bone.name,tuple(tuple(row) for row in rig.pose.bones[bone.name].matrix_basis))
                     for bone in contract.bones)==before_pose
        duplicate=take_gateway.publish_take(bpy.context,rig,take,mapping=mapping,
            current_identity=take.identity,expected_revision=rig_source_revision(rig,contract))
        assert not duplicate.applied and "consumed" in duplicate.reason.lower(),duplicate
    return {"rig_solved_publication":True,"rig_one_operation_undo":True,
            "rig_save_reopen":True,"rig_prior_action_and_pose_preserved":True,
            "rig_raw_take_and_bone_actions_persisted":True,
            "rig_existing_action_edit_rejects_review":True,"hardware_tested":False}
