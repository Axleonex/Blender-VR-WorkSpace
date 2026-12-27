"""Actual Blender object/pose API with synthetic native input; no hardware trial."""
import sys
import json
from pathlib import Path
from uuid import uuid4
root=str(Path(__file__).resolve().parents[2])
if root not in sys.path:sys.path.insert(0,root)


def run(context=None):
    import bpy
    from bvr_workspatial.coordinates import Pose,compose
    from bvr_workspatial.puppetry.rig_adapter import create_reference_rig,admit_rig,rig_source_revision,native_pose
    from bvr_workspatial.puppetry.preview import prepare_rig_preview
    from bvr_workspatial.tools.live_mocap import create_native_session,native_observations
    from bvr_workspatial.native_xr import NativeSnapshot,MENU_ENTRIES
    context=context or bpy.context
    scene=context.scene
    old_fps,old_base,old_frame=scene.render.fps,scene.render.fps_base,scene.frame_current
    source=None;session=None;preview=None;original_action=None
    try:
        scene.render.fps=30;scene.render.fps_base=1.001;scene.frame_set(12)
        source=create_reference_rig(context)
        contract=admit_rig(source)
        original_action=bpy.data.actions.new("BVR preservation check")
        source.animation_data_create().action=original_action
        source.pose.bones["head"].keyframe_insert(data_path="location",index=0,frame=1)
        source.pose.bones["head"].keyframe_insert(data_path="location",index=0,frame=2)
        context.view_layer.update()
        before=rig_source_revision(source,contract)
        old_data=source.data
        preview=prepare_rig_preview(source,contract)
        units=1/scene.unit_settings.scale_length
        world=native_pose(source.matrix_world);scale=source.scale[0]
        poses=tuple((role,compose(world,Pose(tuple(v*scale for v in contract.by_name[name].head))))
                    for role,name in contract.role_bones)
        def snapshot(t,values):
            return NativeSnapshot("SOFTWARE-FIXTURE",1,t,values,(),True,"SYNTHETIC;NO-HARDWARE",(("LEFT",0),("RIGHT",0)),(("LEFT",MENU_ENTRIES[0]),("RIGHT",MENU_ENTRIES[0])),())
        session=create_native_session(source,contract,snapshot(1000,poses),"software-origin",
                                      units,"MOCAP","LEFT",True,preview=preview)
        assert session.identity.source_revision==before
        assert session.frame_rate.fps==scene.render.fps
        assert abs(float(session.frame_rate.fps_base)-scene.render.fps_base)<1e-9
        assert session.starting_frame==12
        session.release_activation();session.arm();session.start(1500)
        moved=tuple((role,Pose((pose.position[0]+(.05*units if role=="head" else 0),
                              pose.position[1]+(.08*units if role=="left_hand" else 0),pose.position[2]),
                             pose.rotation)) for role,pose in poses)
        metric,observations=native_observations(snapshot(2000,moved),units)
        frame=session.update(metric,observations,2000)
        context.view_layer.update()
        assert source.data is old_data
        assert source.animation_data.action is original_action
        assert rig_source_revision(source,contract)==before
        assert preview.object.data is not source.data
        assert preview.object.animation_data is None
        assert preview.object.pose.bones["head"].matrix_basis != source.pose.bones["head"].matrix_basis
        take=session.stop()
        assert len(take.observations)==22
        assert all(o.validity.value=="unknown" for o in take.observations)
        assert len([c for c in take.channels if c.channel_id.startswith("tracker:")])==6
        assert len([c for c in take.channels if c.channel_id.startswith("bone:")])==16
        assert "inferred-IK" in dict(frame.classifications).values()
        session.discard();snap=session.snap_pose(str(uuid4()))
        assert len(snap.observations)==22
        assert session.review.take_id==snap.take_id
        slot=source.animation_data.action_slot
        curve=original_action.layers[0].strips[0].channelbag(slot).fcurves[0]
        pointer=original_action.as_pointer()
        curve.keyframe_points[0].co[1]=.2
        assert original_action.as_pointer()==pointer
        assert rig_source_revision(source,contract)!=before
        try:
            session.update(metric,observations,3000)
        except ValueError:
            pass
        else:
            raise AssertionError("Existing Action content change must suspend capture authority")
        assert session.suspended
        result={"native_blender":bpy.app.version_string,"synthetic_input":True,
                "fixture_bones":len(contract.bones),"raw_channels":6,"solved_channels":16,
                "recorded_observations":len(take.observations),"snapshot_observations":len(snap.observations),
                "source_preserved":True,"rational_fps_preserved":True,"existing_action_edit_invalidates":True,"source_revision":before}
        session.stop_preview()
        assert preview.closed
        assert source.name in bpy.data.objects
        return result
    finally:
        if session:session.stop_preview()
        elif preview:preview.close()
        if source and source.name in bpy.data.objects:
            data=source.data;bpy.data.objects.remove(source,do_unlink=True)
            if data.users==0:bpy.data.armatures.remove(data)
        if original_action and original_action.users==0:bpy.data.actions.remove(original_action)
        scene.render.fps=old_fps;scene.render.fps_base=old_base;scene.frame_set(old_frame)


if __name__=="__main__":
    print("BVR_RIG_SOFTWARE_RESULT",json.dumps(run(),sort_keys=True))
