"""Run inside Blender with a fresh, disposable user configuration on both launches."""
import bpy
import importlib
import json
from pathlib import Path
import sys
from bl_pkg.bl_extension_cli import subcmd_repo, subcmd_pkg
from bl_pkg.cli.blender_ext import pkg_manifest_from_archive_and_validate

phase, archive, directory = sys.argv[sys.argv.index("--")+1:]
base = Path(directory).resolve()
root = Path(__file__).resolve().parents[1]
assert any(base.is_relative_to((root/"docs/evidence"/folder).resolve())
           for folder in ("expansion","editions"))
assert Path(bpy.utils.user_resource("CONFIG")).resolve() == base/"config"
repo_id = "bvr_shot_check"
repo = base/"extensions"/repo_id
name = "bl_ext." + repo_id + ".bvr_workspatial"
manifest = pkg_manifest_from_archive_and_validate(archive,strict=True)
assert not isinstance(manifest,str),manifest
if phase=="install":
    repo.mkdir(parents=True,exist_ok=False)
    assert subcmd_repo.add(name="BVR disposable verification",repo_id=repo_id,
        directory=str(repo),url="",access_token="",source="USER",cache=False,
        clear_all=False,no_prefs=False)
    assert subcmd_pkg.install_file(filepath=archive,repo_id=repo_id,
                                  enable_on_install=True,no_prefs=False)
    bpy.ops.wm.save_userpref()
elif phase!="restart":
    raise ValueError("Specify install or restart")

assert name in bpy.context.preferences.addons.keys()
module=importlib.import_module(name)
assert Path(module.__file__).resolve().is_relative_to(repo)
import tomllib
installed = tomllib.loads((repo/"bvr_workspatial/blender_manifest.toml").read_text())
assert installed["version"]=="0.3.0" and module._registered
edition = module.EDITION
extended = edition=="Extended"
assert edition in ("Core","Extended") and edition in Path(archive).name
assert not module.integration_error and bool(module._optional)==extended
assert hasattr(bpy.types.WindowManager,"bvr_integrations")==extended
assert (repo/"bvr_workspatial/integrations").is_dir()==extended
if extended:
    cfg = bpy.context.window_manager.bvr_integrations
    assert cfg.core_only
    cfg.core_only = False
    cfg.flatten = True
    assert bpy.ops.bvr.integrate(tool="flatten",radius=4)=={"FINISHED"}
    cfg.core_only = True
assert bpy.ops.bvr.fixture(kind="SHOT")=={"FINISHED"}
assert bpy.ops.bvr.prepare()=={"FINISHED"}
assert len(module.app.get().object_refs)==4
assert bpy.ops.bvr.command(command="EXTRUDE")=={"FINISHED"}
assert bpy.ops.bvr.command(command="CANCEL")=={"FINISHED"}
assert not module.app.get().job and not module.app.get().xr
if phase=="restart":
    assert bpy.ops.preferences.addon_disable(module=name)=={"FINISHED"}
    assert not hasattr(bpy.types.Scene,"bvr_workspatial")
    assert not hasattr(bpy.types.WindowManager,"bvr_integrations")
    assert bpy.ops.preferences.addon_enable(module=name)=={"FINISHED"}
    assert hasattr(bpy.types.WindowManager,"bvr_integrations")==extended
    assert hasattr(bpy.types.Scene,"bvr_workspatial")
    entry=next(x for x in bpy.context.preferences.extensions.repos if x.module==repo_id)
    assert Path(entry.directory).resolve()==repo
    assert subcmd_pkg.remove(packages=[repo_id+".bvr_workspatial"],no_prefs=True)
    assert not (repo/"bvr_workspatial").exists()
    assert not hasattr(bpy.types.Scene,"bvr_workspatial")
    assert not hasattr(bpy.types.WindowManager,"bvr_integrations")
record={"phase":phase,"version":installed["version"],"edition":edition,"passed":True,"strict_manifest":True,
        "scratch_fixture":True,"isolated_preferences":True,"hardware_tested":False,
        "disable_enable_remove":phase=="restart"}
(base/(phase+".json")).write_text(json.dumps(record,indent=2))
print("BVR verified",record)
