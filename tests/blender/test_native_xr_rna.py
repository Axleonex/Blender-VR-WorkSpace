"""Actual Blender5.2 RNA/headless lifecycle checks; no headset trial."""
import bpy
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from bvr_workspatial.native_xr import NativeXR, MENU_ENTRIES

class NativeRNATests(unittest.TestCase):
    def test_inspected_collection_signatures(self):
        def required(type_name,function):
            return [p.identifier for p in getattr(bpy.types,type_name).bl_rna.functions[function].parameters
                    if not p.is_output and p.is_required]
        self.assertEqual(required("XrActionMaps","new"),["xr_session_state","name","replace_existing"])
        self.assertEqual(required("XrActionMaps","remove"),["xr_session_state","actionmap"])
        self.assertEqual(required("XrActionMapItems","new"),["name","replace_existing"])
        self.assertEqual(required("XrActionMapBindings","new"),["name","replace_existing"])
        self.assertEqual(bpy.types.XrSessionState.bl_rna.properties["active_actionmap"].type,"INT")

    def test_all_profile_requests_match_installed_action_type_enum(self):
        # No XR session is started: replay production bindings against strict
        # contract doubles and cross-check every requested type with real RNA.
        import runpy
        from bvr_workspatial.xr_adapter import CANDIDATE_PROFILES
        contracts=runpy.run_path(str(ROOT/"tests/test_native_xr.py"),run_name="bvr_rna_contracts")
        allowed={item.identifier for item in bpy.types.XrActionMapItem.bl_rna.properties["type"].enum_items}
        for profile in CANDIDATE_PROFILES:
            with self.subTest(profile=profile):
                case=contracts["NativeXRTests"]("test_start_snapshot_and_resource_cleanup")
                case.setUp()
                try:
                    case.xr.configure_profile(profile)
                    started=case.xr.start()
                    self.assertTrue(started.running,started.reason)
                    for item in case.state.actionmaps[0].actionmap_items:
                        self.assertIn(item.type,allowed)
                        self.assertEqual(item.type,"POSE" if item.name in ("grip","aim") else "FLOAT")
                finally:
                    case.tearDown()

    def test_native_runtime_method_surface(self):
        required=("is_running","action_set_create","action_create","action_binding_create",
                  "controller_pose_actions_set","active_action_set_set","action_state_get",
                  "controller_grip_location_get","controller_grip_rotation_get")
        for method in required:
            self.assertIn(method,bpy.types.XrSessionState.bl_rna.functions.keys())
        self.assertTrue(hasattr(bpy.app.handlers,"xr_session_start_pre"))
        self.assertTrue(bpy.app.build_options.xr_openxr)

    def test_headless_start_refuses_without_source_or_resource_mutation(self):
        before_objects=tuple(o.as_pointer() for o in bpy.data.objects)
        before_actions=tuple(a.as_pointer() for a in bpy.data.actions)
        before_handlers=tuple(bpy.app.handlers.xr_session_start_pre)
        adapter=NativeXR(bpy.context)
        snapshot=adapter.start()
        self.assertFalse(snapshot.running)
        self.assertIn("foreground",snapshot.reason)
        adapter.stop()
        self.assertEqual(tuple(bpy.app.handlers.xr_session_start_pre),before_handlers)
        self.assertEqual(tuple(o.as_pointer() for o in bpy.data.objects),before_objects)
        self.assertEqual(tuple(a.as_pointer() for a in bpy.data.actions),before_actions)
        with self.assertRaises(ValueError):
            adapter.configure_body_trackers(True) # inspected5.2 is insufficient

if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(NativeRNATests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({"blender_version":bpy.app.version_string,
                      "build_hash":bpy.app.build_hash.decode(),
                      "tests_run":result.testsRun,"successful":result.wasSuccessful(),
                      "native_input_and_headset_trial":"DEFERRED_UNVERIFIED",
                      "menu_entries":len(MENU_ENTRIES)}))
    if not result.wasSuccessful():raise RuntimeError("Actual Blender native RNA checks failed")
