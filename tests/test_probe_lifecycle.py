"""Synthetic resource checks. These never qualify Blender or physical XR."""
import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import patch


class ProbeLifecycle(unittest.TestCase):
    def setUp(self):
        self.handlers = []
        self.timers = []
        self.fail_handler = False
        def add(*args):
            if self.fail_handler:
                raise RuntimeError("injected registration failure")
            handle = object()
            self.handlers.append(handle)
            return handle
        def remove(handle, region):
            self.handlers.remove(handle)
        space = types.SimpleNamespace(draw_handler_add=add, draw_handler_remove=remove)
        bpy = types.ModuleType("bpy")
        bpy.app = types.SimpleNamespace(background=False)
        bpy.types = types.SimpleNamespace(Operator=type("Operator", (), {}),
                                         Panel=type("Panel", (), {}), SpaceView3D=space)
        gpu = types.ModuleType("gpu")
        shader = types.SimpleNamespace(bind=lambda: None,
                                       uniform_float=lambda *args: None)
        gpu.shader = types.SimpleNamespace(from_builtin=lambda name: shader)
        batch_module = types.ModuleType("gpu_extras.batch")
        batch_module.batch_for_shader = lambda *args: types.SimpleNamespace(draw=lambda shader: None)
        modules = {"bpy": bpy, "gpu": gpu, "gpu_extras": types.ModuleType("gpu_extras"),
                   "gpu_extras.batch": batch_module}
        self.patch = patch.dict(sys.modules, modules)
        self.patch.start()
        spec = importlib.util.spec_from_file_location(
            "_bvr_probe_test", pathlib.Path(__file__).parents[1] / "probes/xr_capability_probe.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        settings = types.SimpleNamespace(show_custom_overlays=False)
        def timer_add(*args, **kwargs):
            timer = object()
            self.timers.append(timer)
            return timer
        wm = types.SimpleNamespace(xr_session_settings=settings,
                                   event_timer_add=timer_add,
                                   event_timer_remove=self.timers.remove)
        self.context = types.SimpleNamespace(window=object(), window_manager=wm)

    def tearDown(self):
        self.patch.stop()

    def test_enable_disable_idempotent_and_resources_owned(self):
        p = self.module.Probe()
        for _ in range(4):
            p.start(self.context)
            p.start(self.context)
            self.assertEqual(len(self.handlers), 1)
            self.assertEqual(len(self.timers), 1)
            self.assertTrue(self.context.window_manager.xr_session_settings.show_custom_overlays)
            p.stop()
            p.stop()
            self.assertFalse(self.context.window_manager.xr_session_settings.show_custom_overlays)
            self.assertEqual(self.handlers, [])
            self.assertEqual(self.timers, [])

    def test_registration_failure_releases_cached_resources(self):
        self.fail_handler = True
        p = self.module.Probe()
        with self.assertRaises(RuntimeError):
            p.start(self.context)
        self.assertIsNone(p.shader)
        self.assertIsNone(p.batch)
        self.assertFalse(p.enabled)
        self.assertFalse(self.context.window_manager.xr_session_settings.show_custom_overlays)
        self.assertEqual(self.handlers, [])

    def test_cleanup_failure_still_removes_other_resources_and_retries(self):
        p = self.module.Probe()
        p.start(self.context)
        remove = self.context.window_manager.event_timer_remove
        def fail(timer):
            raise RuntimeError("injected cleanup error")
        self.context.window_manager.event_timer_remove = fail
        self.assertFalse(p.stop())
        self.assertFalse(p.enabled)
        self.assertEqual(self.handlers, [])
        self.assertEqual(len(self.timers), 1)
        self.assertFalse(self.context.window_manager.xr_session_settings.show_custom_overlays)
        with self.assertRaises(RuntimeError):
            p.start(self.context)
        self.context.window_manager.event_timer_remove = remove
        self.assertTrue(p.stop())
        self.assertEqual(self.timers, [])

    def test_batch_build_failure_is_cleaned(self):
        module = sys.modules["gpu_extras.batch"]
        def fail(*args):
            raise RuntimeError("injected batch creation error")
        module.batch_for_shader = fail
        p = self.module.Probe()
        with self.assertRaises(RuntimeError):
            p.start(self.context)
        self.assertIsNone(p.shader)
        self.assertIsNone(p.batch)
        self.assertEqual(self.handlers, [])
        self.assertEqual(self.timers, [])

    def test_draw_uses_prebuilt_batch_and_bounds_samples(self):
        p = self.module.Probe()
        p.start(self.context)
        batch = p.batch
        for _ in range(600):
            p.draw()
        self.assertIs(p.batch, batch)
        self.assertEqual(len(p.draw_costs_ns), self.module.MAX_SAMPLES)
        p.stop()


if __name__ == "__main__":
    unittest.main()
