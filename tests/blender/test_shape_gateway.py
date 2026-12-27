"""Integrated software-only trial on a real Blender scene."""
from types import SimpleNamespace
import bpy
from bvr_workspatial import app, geometry_gateway as gateway
from bvr_workspatial.fixtures import make_stage
from bvr_workspatial.coordinates import Pose


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("expected rejection")


def run(context):
    a,b,c,cam = make_stage(context)
    props = context.scene.bvr_workspatial
    props.mode="STAGE"
    props.confirm_right=True
    props.confirm_left=True
    state=app.Application(context)
    state.prepare((a,b,c,cam))
    props.face_index=max(a.data.polygons,key=lambda p:p.normal.z).index
    state.command("EXTRUDE")
    job=state.job
    state.command("FRAME")
    assert state.job is job and props.mode=="STAGE" and a.data==b.data
    state.command("CANCEL")
    reject(lambda:gateway.commit(job))
    assert a.data==b.data
    state.command("EXTRUDE")
    job=state.job
    count=len(bpy.data.meshes)
    reject(lambda:gateway.commit(job,fail=True))
    assert a.data==b.data and len(bpy.data.meshes)==count
    state.cancel()
    state.command("EXTRUDE")
    a.data.polygons[0].flip()
    reject(lambda:state.command("APPLY"))
    a.data.polygons[0].flip()
    a.data.update()
    context.view_layer.update()
    state.prepare((a,b,c,cam))
    def hand(point):
        state.last_native=SimpleNamespace(poses=(("right_hand",Pose(point)),))
    hand((-2.5,4,4))
    state.command("EXTRUDE","RIGHT")
    assert state.job.lines
    state.command("APPLY")
    assert len(a.data.vertices)==12 and max(v.co.z for v in a.data.vertices)==1.25
    assert len(b.data.vertices)==8 and a.data!=b.data
    state.refresh()
    context.view_layer.objects.active=c
    props.face_index=0
    state.command("DAB")
    state.command("APPLY")
    assert 0 < sum(v.co.z!=0 for v in c.data.vertices) < 100
    state.refresh()
    hand((0,0,1))
    state.command("CUE","RIGHT")
    for x in (1,2):
        state.job.sample(Pose((x,0,1)),1)
    state.command("CUE","RIGHT",edge="RELEASE")
    before=set(bpy.data.objects)
    state.command("APPLY")
    cue,=set(bpy.data.objects)-before
    drawing=cue.data.layers[0].frames[0].drawing
    assert len(drawing.strokes[0].points)==3
    state.refresh()
    props.mode="KEYS"
    context.view_layer.objects.active=a
    a.keyframe_insert(data_path="location",frame=1)
    anim=a.animation_data
    original=(anim.action,anim.action_slot)
    state.prepare((a,))
    props.pose_offset=(0,0,0)
    state.command("POSE_A")
    reject(lambda:state.command("APPLY"))
    props.pose_offset=(1,0,0)
    state.command("POSE_B")
    job=state.job
    reject(lambda:gateway.commit(job,fail=True))
    assert not anim.nla_tracks and (anim.action,anim.action_slot)==original
    state.cancel()
    props.pose_offset=(0,0,0)
    state.command("POSE_A")
    props.pose_offset=(1,0,0)
    state.command("POSE_B")
    state.command("APPLY")
    track=anim.nla_tracks[-1]
    assert track.mute and (anim.action,anim.action_slot)==original
    curves=track.strips[0].action.layers[0].strips[0].channelbags[0].fcurves
    assert all([p.co.x for p in curve.keyframe_points]==[1,25] for curve in curves)
    assert all(p.interpolation=="LINEAR" for curve in curves for p in curve.keyframe_points)
    props.mode="STAGE"
    state.close()
    return {"shared_mesh":True,"stale_topology":True,"duplicate_cancel":True,
            "extrude":True,"brush":True,"drawing":True,"pose_pair":True,
            "rollback":True,"headset_tested":False}
