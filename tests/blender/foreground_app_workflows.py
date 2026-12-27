"""Cached GPU feedback and explicit save checks; no XR session."""
import bpy
from pathlib import Path
from bvr_workspatial import app
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.ui import SpatialRenderer

def run(context):
    renderer=SpatialRenderer()
    renderer.start()
    from bvr_workspatial.app import Display
    renderer.update(Display("Software GPU cache","Place","RIGHT",
        (("LEFT","Select"),("RIGHT","Select")),Pose(),Pose(),Pose(),1.0,
        "Not applied",(),()),1.0)
    assert renderer.batches
    base_batches=len(renderer.batches)
    renderer.update(Display("Feedback values","Aim","LEFT",(),Pose(),Pose(),Pose(),1.0,
        "Applied to scene",(),(),current_pose=Pose(),
        transform_values=("CURRENT XYZ SCENE UNITS 0 0 0","PREVIEW XYZ METRES 1 2 3",
                          "STEP 0.001 METRES / 0.1 DEGREES"),
        capture_values=("CAPTURE RECORDING ELAPSED 1.00 S","REMAIN 9.00 S / 10 SAMPLES / 100 BYTES",
                        "GAPS 0 / NONE"),
        camera_frustum=((0.0,0.0,0.0),(1.0,0.0,0.0)),
        trajectory=((0.0,0.0,0.0),(0.0,1.0,0.0))),1.0)
    assert len(renderer.batches)>base_batches
    renderer.stop()
    renderer.stop()
    assert renderer.handler is None
    instance=app.get(context)
    instance.persistence.source_changed("software-save-revision",applied=True)
    root=Path(__file__).resolve().parents[2]
    path=root/"docs/evidence/software/tmp/app-persistence.blend"
    path.parent.mkdir(parents=True,exist_ok=True)
    ticket=instance.persistence.begin_save(str(path))
    # Avoid nesting the automatic save_pre ticket during this explicit verifier.
    from bvr_workspatial import ui
    bpy.app.handlers.save_pre.remove(ui._save_pre)
    try:
        result=bpy.ops.wm.save_as_mainfile(filepath=str(path),check_existing=False)
    finally:
        bpy.app.handlers.save_pre.append(ui._save_pre)
    assert result=={"FINISHED"}
    assert instance.persistence.finish_save(ticket,True,bpy.data.is_dirty)
    assert instance.persistence.snapshot.status.value=="Saved to file"
    # Exercise the actual command operator wrapper and reacquire IDs after Undo.
    from types import SimpleNamespace
    target=bpy.data.objects.new("BVR Foreground Command Target",None)
    context.scene.collection.objects.link(target)
    context.view_layer.update()
    context.scene.bvr_workspatial.mode="STAGE"
    context.scene.bvr_workspatial.confirm_right=True
    instance.prepare((target,))
    instance.last_native=SimpleNamespace(session="software-command",generation=0,
        poses=(("right_hand",Pose((0,0,1))),),running=True)
    instance.origin_identity="software-command-origin"
    instance.interaction.released(instance.interaction.snapshot.generation)
    instance.select()
    capture=instance.interaction.snapshot.capture
    assert capture is not None
    instance.interaction.preview(capture.token,Pose((.2,0,0)))
    uid=capture.source_id
    bpy.ops.ed.undo_push(message="BVR command wrapper baseline")
    assert bpy.ops.bvr.command("EXEC_DEFAULT",True,command="APPLY")=={"FINISHED"}
    from bvr_workspatial.blender_gateway import resolve
    assert abs(resolve(uid,context).location.x-.2)<1e-6
    assert bpy.ops.ed.undo()=={"FINISHED"}
    assert abs(resolve(uid,bpy.context).location.x)<1e-6
    instance.context=bpy.context
    instance.refresh()
    assert instance.manifest.targets[0].source.source_id==uid
    app.shutdown()
    return {"command_wrapper_one_step_undo":True,"stable_uid_refresh":True,"gpu_cache_and_teardown":True,"feedback_gpu_batches":True,"explicit_save_confirmed":True,"headset_tested":False}
