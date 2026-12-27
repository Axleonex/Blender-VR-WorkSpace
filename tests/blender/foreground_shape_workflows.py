"""Exercise real operators, undo and a reopened shot in a disposable foreground Blender."""
import bpy
from pathlib import Path
from types import SimpleNamespace
from time import monotonic_ns
from bvr_workspatial import app
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.capture.schema import Observation, Pose as Recorded, Validity
from bvr_workspatial.fixtures import make_stage


def performance_pass(context,mode):
    from bvr_workspatial.puppetry.rig_adapter import create_reference_rig,native_pose
    from bvr_workspatial.native_xr import NativeSnapshot,MENU_ENTRIES
    from bvr_workspatial.coordinates import compose
    settings=context.scene.bvr_workspatial
    settings.mode=mode
    for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot"):
        setattr(settings,field,True)
    rig=create_reference_rig(context)
    state=app.Application(context)
    state.prepare((rig,))
    contract=state.rig_contract
    world=native_pose(rig.matrix_world)
    poses=tuple((role,compose(world,Pose(tuple(v*rig.scale[0] for v in contract.by_name[name].head))))
                for role,name in contract.role_bones)
    def sample(when,values):
        state.last_native=NativeSnapshot("fixture-"+mode,1,when,values,(),True,"SYNTHETIC",
            (("LEFT",0),("RIGHT",0)),(("LEFT",MENU_ENTRIES[0]),("RIGHT",MENU_ENTRIES[0])),())
    start=monotonic_ns()
    state.origin_identity="software-fixture"
    sample(start,poses)
    state.calibrate()
    sample(start+1,poses)
    state._update_performer(state.last_native)
    state.arm()
    state.performer.start(start+2)
    for frame in range(1,11):
        moved=tuple((role,Pose((p.position[0]+(.005*frame if role=="head" else 0),
                            p.position[1]+(.008*frame if role=="right_hand" else 0),p.position[2]),p.rotation))
                    for role,p in poses)
        sample(start+2+frame*50_000_000,moved)
        state._update_performer(state.last_native)
    take=state.stop_take()
    state.close()
    result=state.publish()
    assert result.applied,result.reason
    return rig.name,result.action_names[0],take.to_json()


def run(context):
    assert not bpy.app.background
    app.shutdown()
    folder=Path(__file__).resolve().parents[2]/"docs/evidence/software/tmp"
    folder.mkdir(exist_ok=True,parents=True)
    a,b,c,cam=make_stage(context)
    names=[o.name for o in (a,b,c,cam)]
    props=context.scene.bvr_workspatial
    props.mode="STAGE"
    props.face_index=max(a.data.polygons,key=lambda p:p.normal.z).index
    context.scene.render.fps=24
    context.scene.render.fps_base=1
    context.scene.frame_set(1)
    context.scene.camera=cam
    cam.keyframe_insert(data_path="location",frame=1)
    cam.keyframe_insert(data_path="location",frame=25)
    earlier=cam.animation_data.action.name
    slot=cam.animation_data.action_slot.identifier
    context.view_layer.update()
    def prepare():
        state=app.get(bpy.context)
        state.prepare(tuple(bpy.context.scene.objects[n] for n in names))
        return state
    def apply(command):
        assert bpy.ops.bvr.command(command=command)=={"FINISHED"}
        assert app.get().job
        assert bpy.ops.bvr.command("EXEC_DEFAULT",True,command="APPLY")=={"FINISHED"}
        assert not app.get().job
    def save(label):
        path=folder/(label+".blend")
        assert bpy.ops.wm.save_as_mainfile(filepath=str(path),check_existing=False)=={"FINISHED"}
        return path
    baseline=save("shot-baseline")
    prepare()
    bpy.ops.ed.undo_push(message="BVR shot baseline")
    apply("EXTRUDE")
    assert len(a.data.vertices)==12 and len(b.data.vertices)==8
    assert bpy.ops.ed.undo()=={"FINISHED"}
    a,b,c,cam=(bpy.context.scene.objects[n] for n in names)
    assert a.data==b.data and len(a.data.vertices)==8
    reverted=save("shot-reverted")
    assert bpy.ops.wm.open_mainfile(filepath=str(reverted))=={"FINISHED"}
    a,b,c,cam=(bpy.context.scene.objects[n] for n in names)
    assert a.data==b.data and len(a.data.vertices)==8
    props=bpy.context.scene.bvr_workspatial
    state=prepare()
    apply("EXTRUDE")
    state.refresh()
    bpy.context.view_layer.objects.active=c
    props.face_index=0
    apply("DAB")
    state.refresh()
    props.confirm_left=True
    state.last_native=SimpleNamespace(poses=(("left_hand",Pose((0,0,1))),))
    state.command("CUE","LEFT")
    state.job.sample(Pose((.5,0,1.3)),1)
    state.job.sample(Pose((1,0,1)),1)
    state.command("CUE","LEFT",edge="RELEASE")
    previous=set(bpy.data.objects)
    state.command("APPLY")
    cue,=set(bpy.data.objects)-previous
    cue_name=cue.name
    props.mode="KEYS"
    state.prepare((a,))
    props.pose_offset=(0,0,0)
    state.command("POSE_A")
    props.pose_offset=(0,0,.5)
    state.command("POSE_B")
    state.command("APPLY")
    props.mode="CAMERA"
    state.prepare((cam,))
    state.role="RIGHT"
    props.confirm_right=True
    props.manual_unknown=True
    state.last_native=SimpleNamespace(session="software",generation=1,running=True,
        poses=(("right_hand",Pose()),),timestamp_ns=monotonic_ns())
    state.origin_identity="synthetic-origin"
    state.calibrate()
    state.arm()
    now=monotonic_ns()
    state.recorder.start(state.recorder.token,now,state.capture_identity)
    state.command("SHAPE")
    assert props.mode=="CAMERA" and "Stop" in state.status
    for i in range(101):
        state.recorder.append(state.recorder.token,Observation("object",now+50_000_000*i,
                              Recorded((i*.01,-3,2),(.8,.6,0,0)),Validity.UNKNOWN),
                              state.capture_identity)
    state.command("CANCEL","LEFT")
    assert len(state.review_take().observations)==101
    assert state.publish().applied
    state.close()
    window=next(w for w in bpy.context.window_manager.windows if any(a.type=="VIEW_3D" for a in w.screen.areas))
    area=next(a for a in window.screen.areas if a.type=="VIEW_3D")
    region=next(r for r in area.regions if r.type=="WINDOW")
    with bpy.context.temp_override(window=window,area=area,region=region):
        performances=[performance_pass(bpy.context,mode) for mode in ("PUPPET","MOCAP")]
    props.mode="STAGE"
    for field in ("confirm_head","confirm_left","confirm_right","confirm_waist","confirm_left_foot","confirm_right_foot","manual_unknown"):
        setattr(props,field,False)
    path=save("shot-applied")
    assert bpy.ops.wm.open_mainfile(filepath=str(path))=={"FINISHED"}
    a,b,c,cam=(bpy.context.scene.objects[n] for n in names)
    assert len(a.data.vertices)==12 and len(b.data.vertices)==8
    assert max(v.co.z for v in c.data.vertices)>0
    assert cam.animation_data.action.name==earlier and cam.animation_data.action_slot.identifier==slot
    assert cam.animation_data.nla_tracks[-1].mute and a.animation_data.nla_tracks[-1].mute
    for name,action,raw in performances:
        rig=bpy.context.scene.objects[name]
        assert rig.animation_data.nla_tracks[-1].mute
        assert bpy.data.actions[action]["bvr_take_json"]==raw
    cue=bpy.data.objects[cue_name]
    stroke=cue.data.layers[0].frames[0].drawing.strokes[0]
    assert len(stroke.points)==3
    stroke.points[1].position=(0,0,0)
    a.data.vertices[0].co.z+=.05
    for obj in (a,cam):
        curve=obj.animation_data.nla_tracks[-1].strips[0].action.layers[0].strips[0].channelbags[0].fcurves[0]
        curve.keyframe_points[0].co.y+=.25
    assert len(b.data.vertices)==8
    return {"shared_mesh_undo":True,"reverted_and_applied_reopened":True,"prior_camera_action":True,
            "editable_cue_geometry_keys":True,"synthetic_camera_seconds":5,"rejected_switch":True,
            "synthetic_puppet_and_six_role_raw_reopened":True,
            "hardware_tested":False}
