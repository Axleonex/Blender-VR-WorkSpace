"""Run using Blender --python-exit-code 2 --python scripts/verify_studio.py -- PHASE PATH OUTPUT.
For install use a new isolated profile. Restart once in the same disposable profile.
For inspect use a clean factory process with no add-on. Never launch an XR session.
"""
from hashlib import sha256
import importlib
import json
from pathlib import Path
import sys
import bpy

phase, source, output = sys.argv[sys.argv.index("--")+1:]
source = Path(source).resolve(strict=True)
output = Path(output).resolve()
assert output.is_dir() and (output / ".studio-test").is_file()
digest = sha256(source.read_bytes()).hexdigest()
result = dict(phase=phase, source=source.name, sha256=digest,
              blender=bpy.app.version_string, hardware_tested=False)


def inspect():
    assert not hasattr(bpy.types.Scene, "bvr_workspatial")
    assert bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)=={"FINISHED"}
    scene=bpy.context.scene
    obj=next(o for o in scene.objects if o.name.startswith("Studio Lantern") and o.animation_data)
    ink=next(o for o in scene.objects if o.get("bvr_ink"))
    point=ink.data.layers[0].frames[0].drawing.strokes[0].points[0]
    point.radius=.027
    assert len(obj.data.vertices)==1648
    obj.data.vertices[10].co.x=.125
    action=obj.animation_data.action
    curves=action.layers[0].strips[0].channelbags[0].fcurves
    curve=next(f for f in curves if f.data_path=="rotation_euler" and f.array_index==1)
    assert [k.co.x for k in curve.keyframe_points]==[1,25]
    assert abs(curve.keyframe_points[1].co.y-curve.keyframe_points[0].co.y)>.3
    for key,v in zip(curve.keyframe_points,(-.36,.42)):
        key.co.y=v
    curve.update()
    names=obj.name,ink.name
    second=output/"independent.blend"
    assert not second.exists()
    assert bpy.ops.wm.save_as_mainfile(filepath=str(second),copy=True)=={"FINISHED"}
    assert bpy.ops.wm.open_mainfile(filepath=str(second),load_ui=False,use_scripts=False)=={"FINISHED"}
    scene=bpy.context.scene
    obj,ink=[scene.objects[n] for n in names]
    assert abs(ink.data.layers[0].frames[0].drawing.strokes[0].points[0].radius-.027)<1e-6
    assert obj.data.vertices[10].co.x==.125
    for f,v in [(1,-.36),(25,.42)]:
        scene.frame_set(f)
        assert abs(obj.rotation_euler.y-v)<1e-5
    assert sha256(source.read_bytes()).hexdigest()==digest
    result.update(independent_reopen=True,point_vertex_both_keys_edited=True,
                  second_copy_sha256=sha256(second.read_bytes()).hexdigest())


def install():
    from bl_pkg.bl_extension_cli import subcmd_repo,subcmd_pkg
    from bl_pkg.cli.blender_ext import pkg_manifest_from_archive_and_validate
    assert phase in {"install","restart"}
    assert Path(bpy.utils.user_resource("CONFIG")).resolve()==output/"config"
    repo_id="bvr_studio_check"
    repo=output/"extensions"/repo_id
    name="bl_ext."+repo_id+".bvr_workspatial"
    manifest=pkg_manifest_from_archive_and_validate(str(source),strict=True)
    assert not isinstance(manifest,str),manifest
    if phase=="install":
        repo.mkdir(parents=True,exist_ok=False)
        assert subcmd_repo.add(name="Disposable Studio check",repo_id=repo_id,
            directory=str(repo),url="",access_token="",source="USER",cache=False,
            clear_all=False,no_prefs=False)
        assert subcmd_pkg.install_file(filepath=str(source),repo_id=repo_id,
                                      enable_on_install=True,no_prefs=False)
        bpy.ops.wm.save_userpref()
    assert name in bpy.context.preferences.addons.keys()
    module=importlib.import_module(name)
    assert Path(module.__file__).resolve().is_relative_to(repo)
    assert module._registered and not module.integration_error and module.EDITION in source.name
    extended=module.EDITION=="Extended"
    assert bool(module._optional)==extended
    assert (repo/"bvr_workspatial/integrations").is_dir()==extended
    if extended:
        cfg=bpy.context.window_manager.bvr_integrations
        assert cfg.core_only
        cfg.core_only=False
        cfg.flatten=True
        assert bpy.ops.bvr.integrate(tool="flatten",radius=4)=={"FINISHED"}
        cfg.core_only=True
    assert bpy.ops.bvr.lantern()=={"FINISHED"}
    context=bpy.context
    a=module.studio.Studio(context)
    for i in range(2):
        a.begin(context,module.studio.Pose(),1,"Ink")
        a.sample(context,module.studio.Pose((.03,0,0)),20_000_001,1)
        a.finish()
        module.studio.apply_once(a)
    assert len(context.scene.objects[a.ink].data.layers[0].frames[0].drawing.strokes)==2
    assert bpy.ops.bvr.fixture(kind="SHOT")=={"FINISHED"}
    assert bpy.ops.bvr.prepare()=={"FINISHED"}
    assert bpy.ops.bvr.command(command="EXTRUDE")=={"FINISHED"}
    assert bpy.ops.bvr.command(command="CANCEL")=={"FINISHED"}
    if phase=="restart":
        assert bpy.ops.preferences.addon_disable(module=name)=={"FINISHED"}
        assert not hasattr(bpy.types.Scene,"bvr_workspatial")
        assert bpy.ops.preferences.addon_enable(module=name)=={"FINISHED"}
        assert hasattr(bpy.types.WindowManager,"bvr_integrations")==extended
        entry=next(x for x in bpy.context.preferences.extensions.repos if x.module==repo_id)
        assert Path(entry.directory).resolve()==repo
        assert subcmd_pkg.remove(packages=[repo_id+".bvr_workspatial"],no_prefs=True)
        assert not (repo/"bvr_workspatial").exists()
        assert not hasattr(bpy.types.Scene,"bvr_workspatial")
    result.update(edition=module.EDITION,manifest=True,two_strokes=True,old_fixture=True,
                  restart_and_removal=phase=="restart")


if phase=="inspect":
    inspect()
else:
    install()
result["passed"]=True
with (output/(phase+".json")).open("x") as stream:
    json.dump(result,stream,indent=2)
print(result)
