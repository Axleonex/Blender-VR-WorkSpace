import importlib.util
from pathlib import Path
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.interaction import CaptureToken,CompletionRequest
from bvr_workspatial import blender_gateway as gateway


def fixture(context):
    path=Path(__file__).resolve().parents[2]/"fixtures/create_staging_scene.py"
    spec=importlib.util.spec_from_file_location("bvr_staging_fixture",path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.create(context)


def request_for(manifest, sequence=1):
    source=manifest.targets[0].source
    moved=Pose((source.pose.position[0]+1,source.pose.position[1],source.pose.position[2]),
               source.pose.rotation)
    return CompletionRequest(CaptureToken("native-test",0,sequence),source.source_id,
                             source.revision,"Place",source.pose,moved)


def ready(context,obj):
    manifest=gateway.prepare(context,(obj,),maximum_targets=1)
    native=gateway.BlenderSceneGateway(manifest)
    native.sync_authority("native-test",0)
    request=request_for(manifest)
    assert native.authorize_capture(request.token)
    return native,request


def run(context):
    gateway.register()
    objects=fixture(context)
    obj=objects["props"][0]
    obj.location.x = 0.75
    # prepare must observe pending local RNA edits without callers manually
    # updating the dependency graph first.
    manifest=gateway.prepare(context,(obj,),maximum_targets=1)
    assert abs(manifest.targets[0].source.pose.position[0] - .75) < 1e-6
    matrix_before=tuple(tuple(row) for row in obj.matrix_world)
    manifest=gateway.prepare(context,(obj,),maximum_targets=1)
    assert tuple(tuple(row) for row in obj.matrix_world)==matrix_before
    native=gateway.BlenderSceneGateway(manifest)
    native.sync_authority("native-test",0)
    request=request_for(manifest)
    assert native.authorize_capture(request.token)
    result=native.commit(request)
    assert result.applied,result.reason
    applied=tuple(tuple(row) for row in obj.matrix_world)
    assert not native.commit(request).applied
    assert tuple(tuple(row) for row in obj.matrix_world)==applied
    native,request=ready(context,obj)
    assert native.revoke_capture(request.token)
    assert not native.commit(request).applied
    assert tuple(tuple(row) for row in obj.matrix_world)==applied
    native,request=ready(context,obj)
    source_before=gateway.source_revision(obj)
    rolled=native.commit(request,fail_after_write=True)
    assert rolled.status=="ROLLED_BACK",rolled.reason
    assert gateway.source_revision(obj)==source_before
    native,request=ready(context,obj)
    obj.data.vertices[0].co.x+=.125
    obj.data.update()
    context.view_layer.update()
    stale=native.commit(request)
    assert not stale.applied
    assert "changed" in stale.reason.lower()
    return {"source_write":True,"duplicate_rejected":True,"cancel_no_write":True,
            "rollback":True,"stale_geometry_rejected":True,"hardware_tested":False}
