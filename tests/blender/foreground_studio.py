"""Synthetic controller exercise of the mixed scene in a real foreground window."""
import bpy
from math import pi
from mathutils import Quaternion
from pathlib import Path
from bvr_workspatial import app
from bvr_workspatial.studio import Studio,apply_once
from bvr_workspatial.studio_tools import revision
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.ui import SpatialRenderer


def run(c):
    app.shutdown()
    root=Path(__file__).resolve().parents[2]/"docs/evidence/software/tmp"
    root.mkdir(parents=True,exist_ok=True)
    c.scene.cursor.location=(0,0,0)
    for o in c.scene.objects:
        o.hide_viewport=True
    c.scene.frame_set(1)
    assert 'FINISHED' in bpy.ops.bvr.lantern()
    c.view_layer.update()
    a=Studio(c)
    app.get(c).studio=a
    obj=a.object(c)
    base=revision(obj)[2]
    bpy.ops.ed.undo_push(message="Lantern baseline")
    rot=tuple(Quaternion((1,0,0),pi/2))
    def pose(x):
        return Pose((x,-.7,1.25),rot)
    head=Pose((0,-1,1.45),rot)
    def event(v,x=0,menu=False,cancel=False):
        a.step_inputs(c,head,{"RIGHT":pose(x)},{"RIGHT":v,"LEFT":0},menu,cancel,a.last_ns+20_000_000,1.)
    event(0)
    event(1)
    event(1)
    event(0)
    assert a.role=="RIGHT" and a.panel.open and not a.draft
    renderer=SpatialRenderer()
    renderer.start()
    try:
        a.panel.point(head,pose(0),1.)
        a.panel.draw(renderer,head,pose(0),a,("Studio","Verify"))
        assert renderer.batches and renderer.overlay
        cache=renderer.overlay[1]
        a.panel.anchor=pose(.2)
        a.panel.draw(renderer,head,pose(.1),a,("Studio","Verify"))
        assert renderer.overlay[1] is cache
        import gpu
        offscreen=gpu.types.GPUOffScreen(128,128)
        try:
            with offscreen.bind():
                renderer.draw()
                assert not renderer.failure,renderer.failure
        finally:
            offscreen.free()
    finally:
        renderer.stop()
    # Exercise the real Application.tick branch, substituting only XR observations.
    from types import SimpleNamespace
    from bvr_workspatial.navigation import NavInput
    from bvr_workspatial.app import Application
    runtime=SimpleNamespace(viewer_scale=1.,navigation_location=(0,0,0),
                            viewer_pose_location=(0,0,0),viewer_pose_rotation=(1,0,0,0),
                            navigation_rotation=(1,0,0,0),navigation_scale=1.)
    harness=SimpleNamespace(scene=c.scene,mode=c.mode,window_manager=SimpleNamespace(xr_session_state=runtime))
    sim=Application(harness)
    sim.studio=Studio(c)
    sim.renderer=SpatialRenderer()
    sim.renderer.start()
    packet=SimpleNamespace(running=True,session="sim",generation=1,
                            poses=(("head",Pose()),),aims=(("RIGHT",Pose()),),
                            navigation=NavInput(),timestamp_ns=0,events=())
    sim.xr=SimpleNamespace(poll=lambda:packet,studio_buttons={"LEFT":0.,"RIGHT":0.})
    try:
        def step(trigger,x=0.,y=0.):
            packet.aims=(("RIGHT",Pose((x,y,0))),)
            packet.timestamp_ns+=20_000_000
            sim.xr.studio_buttons["RIGHT"]=trigger
            assert sim.tick(),sim.status
        step(0)
        step(1)
        step(0)
        step(1,0,.155)
        step(0)
        assert sim.studio.panel.page=="Drawing",sim.status
        step(1,-.178,.118)
        step(0)
        step(1)
        step(1,.02)
        assert sim.studio.draft and sim.studio.draft["down"],sim.status
        packet.generation+=1
        step(1,.04)
        assert not sim.studio.draft and not sim.studio.role
    finally:
        sim.renderer.stop()
    a.action(c,"Ink",pose(0),1)
    event(1,-.02)
    event(1,.02)
    event(0)
    assert a.draft and not a.draft["down"]
    apply_once(a)
    ink=a.ink
    assert ink in c.scene.objects
    event(0)
    a.tool="Clay"
    event(1,-.03)
    event(1,.02)
    event(0,cancel=True)
    assert not a.draft and revision(obj)[2]==base
    event(0)
    event(1,-.03)
    event(1,.02)
    event(0)
    apply_once(a)
    changed=revision(obj)[2]
    assert changed!=base and changed[1392:]==base[1392:]
    assert bpy.ops.ed.undo()=={"FINISHED"}
    assert revision(a.object(c))[2]==base and ink in c.scene.objects
    assert bpy.ops.ed.redo()=={"FINISHED"}
    assert revision(a.object(c))[2]==changed
    # The second grab starts at the evaluated first pose. Swing by 0.50 radians.
    for f,angle in [(1,-.23),(25,.50)]:
        a.change_frame(c,f)
        p=pose(0)
        a.begin(c,p,1,"Key pose")
        q=Quaternion((0,1,0),angle)@Quaternion(rot)
        a.sample(c,Pose(p.position,tuple(q)),20_000_001,1.)
        a.finish()
        apply_once(a)
    a.change_frame(c,1)
    first=a.object(c).matrix_world.copy()
    a.change_frame(c,25)
    assert first!=a.object(c).matrix_world
    c.scene.bvr_workspatial.studio_folder=str(root)
    dst=a.checkpoint(c)
    assert dst.is_file()
    app.shutdown()
    return dict(checkpoint=str(dst),hand_neutral=True,gpu_batches=True,undo_redo=True,
                injected_tick_and_rebind=True,offscreen_draw=True,
                handle_unchanged=True,two_distinct_poses=True,hardware_tested=False)
