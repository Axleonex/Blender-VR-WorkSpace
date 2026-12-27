"""Route native-format input through the actual workspace without starting OpenXR."""
from types import SimpleNamespace as NS
from time import monotonic_ns
from bvr_workspatial import app
from bvr_workspatial.fixtures import make_stage
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.xr_adapter import SemanticEvent
from bvr_workspatial.native_xr import NativeXR


def run(context):
    a,b,c,cam=make_stage(context)
    settings=context.scene.bvr_workspatial
    settings.mode="STAGE"
    state=app.Application(context)
    state.prepare((a,b,c,cam))
    controls=NativeXR(context)
    controls.set_palette("STAGE")
    class Fake:
        viewer_pose_location=(0,0,1)
        viewer_pose_rotation=(1,0,0,0)
        viewer_scale=1
        navigation_location=(0,0,0)
        navigation_rotation=(1,0,0,0)
        navigation_scale=1
    state.context=NS(scene=context.scene,window_manager=NS(xr_session_state=Fake()))
    snap=NS(session="injected",generation=1,running=True,reason="",events=(),menus=(),
            poses=(("right_hand",Pose((-2.5,4,4))),("left_hand",Pose((0,4,4)))))
    state.xr=NS(poll=lambda:snap,select_command=controls.select_command,
                reset_input=controls.reset_input,stop=lambda:NS(running=False,reason=""))
    state.native_identity=(snap.session,1)
    state.origin_identity=state._origin()
    settings.confirm_right=True
    def emit(index,cmd,edge="PRESS",gen=None):
        gen=gen or snap.generation
        snap.timestamp_ns=monotonic_ns()
        snap.events=(SemanticEvent(snap.session,gen,"RIGHT",cmd,edge,snap.timestamp_ns,
                                   (snap.session,gen,index)),)
        assert state.tick(),state.status
    emit(1,"EXTRUDE")
    assert state.job and state.display.author_lines,state.status
    emit(2,"EXTRUDE","RELEASE")
    emit(3,"FRAME")
    assert state.job and state.mode=="STAGE"
    snap.generation=2
    emit(4,"APPLY")
    assert not settings.confirm_right and not state.job and a.data==b.data
    emit(5,"EXTRUDE",gen=1)
    assert not state.job
    settings.confirm_right=True
    emit(6,"EXTRUDE")
    assert state.job
    emit(7,"EXTRUDE","RELEASE")
    emit(8,"APPLY")
    assert len(a.data.vertices)==12 and len(b.data.vertices)==8,state.status
    emit(8,"APPLY")
    assert len(a.data.vertices)==12 and state.last_serial==8
    state.close()
    return {"rebind_drops_pending":True,"old_session_rejected":True,
            "duplicate_rejected":True,"fresh_apply_once":True,"hardware_tested":False}
