"""Software observations in Blender scratch data, never physical XR evidence."""
from types import SimpleNamespace
from time import monotonic_ns
import bpy
from bvr_workspatial import app
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.capture.schema import Observation,Pose as RecordedPose,Validity

def _target(context,kind="EMPTY"):
    data=bpy.data.cameras.new("BVR Software Camera") if kind=="CAMERA" else None
    obj=bpy.data.objects.new("BVR Software Target",data)
    context.scene.collection.objects.link(obj)
    obj.location=(0,0,0)
    return obj

def run(context):
    target=_target(context)
    settings=context.scene.bvr_workspatial
    settings.mode="STAGE"
    settings.confirm_left=True
    settings.confirm_right=True
    instance=app.Application(context)
    instance.prepare((target,))
    instance.last_native=SimpleNamespace(session="software-observation",generation=0,
        poses=(("right_hand",Pose((0,0,1))),),running=True,timestamp_ns=monotonic_ns())
    instance.origin_identity="software-origin"
    instance.interaction.released(instance.interaction.snapshot.generation)
    instance.select()
    capture=instance.interaction.snapshot.capture
    assert capture is not None
    before=tuple(target.location)
    from bvr_workspatial.precision import translation_nudge
    instance.interaction.preview(capture.token,translation_nudge(capture.preview_pose,0,1,.1))
    instance.preview=instance.interaction.snapshot.capture.preview_pose
    feedback=instance.cache_feedback()
    assert feedback.current_pose==capture.initial_pose
    assert any("CURRENT XYZ SCENE UNITS" in line for line in feedback.transform_values)
    assert any("PREVIEW XYZ METRES" in line for line in feedback.transform_values)
    assert any("STEP 0.01 METRES" in line for line in feedback.transform_values)
    result=instance.apply_stage()
    assert result.applied,result
    assert abs(target.location.x-.1)<1e-6
    assert instance.apply_stage() is None
    instance.refresh()
    instance.interaction.released(instance.interaction.snapshot.generation)
    instance.select()
    instance.cancel()
    assert abs(target.location.x-.1)<1e-6
    # Camera uses a frozen hand offset and publishes a separate take.
    camera=_target(context,"CAMERA")
    camera.location=(.5,0,1)
    settings.mode="CAMERA"
    settings.manual_unknown=True
    recorder=app.Application(context)
    recorder.prepare((camera,))
    recorder.last_native=SimpleNamespace(session="software-camera",generation=0,
        poses=(("right_hand",Pose((0,0,1))),),running=True,timestamp_ns=monotonic_ns())
    recorder.origin_identity="software-origin"
    recorder.calibrate()
    recorder.arm()
    assert any("CAPTURE ARMED" in line for line in recorder.display.capture_values)
    assert any("7000 SAMPLES" in line for line in recorder.display.capture_values)
    now=monotonic_ns()
    recorder.recorder.start(recorder.recorder.token,now,recorder.capture_identity)
    feedback=recorder.cache_feedback(now+50_000_000)
    assert any("CAPTURE RECORDING ELAPSED 0.05 S" in line for line in feedback.capture_values)
    for i in range(6):
        recorder.recorder.append(recorder.recorder.token,Observation("object",now+i*50_000_000,
            RecordedPose((.5+i*.1,0,1),(1,0,0,0)),Validity.UNKNOWN),
            recorder.capture_identity)
    take=recorder.stop_take()
    feedback=recorder.cache_feedback(now+300_000_000)
    assert any("CAPTURE STOPPED" in line for line in feedback.capture_values)
    assert any("GAPS 0" in line for line in feedback.capture_values)
    assert len(feedback.camera_frustum)==16
    assert len(feedback.trajectory)==10
    assert all(isinstance(point,tuple) for point in feedback.camera_frustum+feedback.trajectory)
    source_before=app.object_pose(camera)
    recorder.units=100.0
    recorder.preview=Pose((100,200,300))
    feedback=recorder.cache_feedback()
    assert "PREVIEW XYZ METRES 1 2 3" in feedback.transform_values
    assert any("1 SCENE UNITS" in line for line in feedback.transform_values if line.startswith("STEP"))
    assert app.object_pose(camera)==source_before
    for i in range(1024):
        recorder._trajectory_points.append((now+i,(float(i),0.0,0.0)))
    assert len(recorder.cache_feedback().trajectory)==510
    assert len(take.observations)==6
    recorder.units=1.0
    from dataclasses import replace
    from bvr_workspatial.capture.schema import Gap
    interrupted=replace(take,gaps=(Gap(now+150_000_000,None,"software-feedback-gap"),))
    recorder.recorder.take=interrupted
    recorder._cache_take_trajectory(interrupted)
    gap_feedback=recorder.cache_feedback()
    assert len(gap_feedback.trajectory)==4
    assert any("GAPS 1" in line for line in gap_feedback.capture_values)
    recorder.recorder.take=take
    recorder._cache_take_trajectory(take)
    recorder.cache_feedback()
    result=recorder.publish()
    assert result.applied,result
    assert recorder.persistence.snapshot.applied_revision==take.take_id
    assert camera.animation_data is not None
    recorder.close()
    instance.close()
    # Native rig coordinator -> continuous take -> editable actual Blender Actions.
    from bvr_workspatial.puppetry.rig_adapter import create_reference_rig,native_pose
    from bvr_workspatial.native_xr import NativeSnapshot,MENU_ENTRIES
    from bvr_workspatial.coordinates import compose
    results=[]
    for mode in ("PUPPET","MOCAP"):
        settings.mode=mode
        for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot"):
            setattr(settings,field,True)
        rig=create_reference_rig(context)
        performance=app.Application(context)
        performance.prepare((rig,))
        units=performance.units
        contract=performance.rig_contract
        world=native_pose(rig.matrix_world)
        poses=tuple((role,compose(world,Pose(tuple(v*rig.scale[0] for v in contract.by_name[name].head))))
                    for role,name in contract.role_bones)
        def snapshot(when,values):
            return NativeSnapshot("APP-SOFTWARE-"+mode,1,when,values,(),True,"SYNTHETIC-NO-HARDWARE",
                (("LEFT",0),("RIGHT",0)),(("LEFT",MENU_ENTRIES[0]),("RIGHT",MENU_ENTRIES[0])),())
        performance.last_native=snapshot(monotonic_ns(),poses)
        performance.origin_identity="software-rig-origin"
        performance.calibrate()
        # Channel selection requires a fresh observed rehearsal before arming.
        performance.last_native=snapshot(monotonic_ns(),poses)
        performance._update_performer(performance.last_native)
        performance.arm()
        started=monotonic_ns()
        performance.performer.start(started)
        values=tuple((role,Pose((p.position[0]+(.05*units if role=="head" else 0),
                          p.position[1]+(.08*units if role=="right_hand" else 0),p.position[2]),p.rotation))
                     for role,p in poses)
        performance.last_native=snapshot(started+50_000_000,values)
        performance._update_performer(performance.last_native)
        reviewed=performance.stop_take()
        publication=performance.publish()
        assert publication.applied,publication.reason
        assert all(name in bpy.data.actions for name in publication.action_names)
        first=bpy.data.actions[publication.action_names[0]]
        assert first["bvr_take_json"]==reviewed.to_json()
        performance.close()
        results.append({"mode":mode,"observations":len(reviewed.observations),
                        "editable_actions":len(publication.action_names)})
    return {"staging_applied_once":True,"cancel_preserved":True,"camera_samples":len(take.observations),
            "camera_take_published":True,"feedback_values_capacity_geometry":True,"rig_publication":results,"headset_tested":False}
