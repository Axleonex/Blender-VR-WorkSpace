"""Native owned puppet preview and one-controller recording with synthetic input."""
import sys,json
from pathlib import Path
from uuid import uuid4
root=str(Path(__file__).resolve().parents[2])
if root not in sys.path:sys.path.insert(0,root)


def run(context=None):
    import bpy
    from bvr_workspatial.coordinates import Pose,compose
    from bvr_workspatial.puppetry.rig_adapter import create_reference_rig,admit_rig,native_pose,rig_source_revision
    from bvr_workspatial.puppetry.preview import prepare_rig_preview,prepare_object_preview
    from bvr_workspatial.tools.live_mocap import create_native_session,native_observations
    from bvr_workspatial.native_xr import NativeSnapshot,MENU_ENTRIES
    context=context or bpy.context
    rig=None;rig_preview=None;session=None;obj=None;obj_preview=None
    old_units=context.scene.unit_settings.scale_length
    try:
        context.scene.unit_settings.scale_length=.01
        mesh=bpy.data.meshes.new("BVR object software fixture")
        mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)])
        obj=bpy.data.objects.new("BVR object software fixture",mesh)
        context.scene.collection.objects.link(obj)
        obj.location=(3,2,1);obj.scale=(2,2,2)
        context.view_layer.update()
        obj_preview=prepare_object_preview(obj)
        obj_preview.update(Pose((4,3,2)))
        assert tuple(obj.location)==(3,2,1)
        assert tuple(obj_preview.object.matrix_world.to_translation())==(4,3,2)
        assert tuple(obj_preview.object.matrix_world.to_scale())==(2,2,2)
        obj_preview.close()
        rig=create_reference_rig(context);context.view_layer.update()
        contract=admit_rig(rig);before=rig_source_revision(rig,contract)
        rig_preview=prepare_rig_preview(rig,contract)
        units=1/context.scene.unit_settings.scale_length
        wrist=contract.by_name["left_hand"]
        neutral=compose(native_pose(rig.matrix_world),Pose(tuple(v*rig.scale[0] for v in wrist.head)))
        def snapshot(t,p):
            return NativeSnapshot("SOFTWARE-PUPPET",1,t,(("left_hand",p),),(),True,"NO-HARDWARE",(("LEFT",0),("RIGHT",0)),(("LEFT",MENU_ENTRIES[0]),("RIGHT",MENU_ENTRIES[0])),())
        session=create_native_session(rig,contract,snapshot(1000,neutral),"software-origin",units,
                                      "PUPPET","LEFT",True,preview=rig_preview)
        assert "bone:left_hand" in session.publication_mapping
        assert len(session.publication_mapping)==6
        session.release_activation();session.arm();session.start(1500)
        moved=Pose((neutral.position[0],neutral.position[1]+5,neutral.position[2]),neutral.rotation)
        poses,observations=native_observations(snapshot(2000,moved),units)
        session.update(poses,observations,2000)
        take=session.stop()
        assert len(take.observations)==1
        assert take.observations[0].channel_id=="bone:left_hand"
        assert rig_source_revision(rig,contract)==before
        assert len(take.channels)==6
        session.set_reference(take)
        session.discard()
        session.select_control("right_hand")
        poses,observations=native_observations(snapshot(2500,moved),units)
        session.update(poses,observations,2500)
        session.release_activation();session.arm();session.start(3000)
        moved_again=Pose((moved.position[0],moved.position[1]+5,moved.position[2]),moved.rotation)
        poses,observations=native_observations(snapshot(3500,moved_again),units)
        session.update(poses,observations,3500)
        replacement=session.stop()
        assert replacement.observations[0].channel_id=="bone:right_hand"
        assert len(replacement.channels)==6
        merged=session.merge_reference(take,replacement)
        assert {k.channel_id for k in merged.keys}=={"bone:left_hand","bone:right_hand"}
        assert merged.reference_take.to_json()==take.to_json()
        assert merged.replacement_take.to_json()==replacement.to_json()
        assert session.identity==take.identity==replacement.identity
        session.discard();snap=session.snap_pose(str(uuid4()))
        assert len(snap.observations)==1
        assert session.review.take_id==snap.take_id
        return {"native_blender":bpy.app.version_string,"synthetic_input":True,"object_source_preserved":True,
                "preview_object_scale_preserved":True,"hand_only_puppet":True,"metres_to_scene_once":True,
                "one_controller_recorded":True,"same_left_controller_two_control_passes":True,"reference_raw_clocks_preserved":True,"rig_source_preserved":True,"snapshot_observations":1}
    finally:
        if session:session.stop_preview()
        elif rig_preview:rig_preview.close()
        if obj_preview:obj_preview.close()
        for item in (obj,rig):
            if item and item.name in bpy.data.objects:
                data=item.data;kind=item.type;bpy.data.objects.remove(item,do_unlink=True)
                if data.users==0:
                    (bpy.data.armatures if kind=="ARMATURE" else bpy.data.meshes).remove(data)
        context.scene.unit_settings.scale_length=old_units


if __name__=="__main__":
    print("BVR_PUPPET_SOFTWARE_RESULT",json.dumps(run(),sort_keys=True))
