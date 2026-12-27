"""Durable injected application regressions; never starts a real XR session."""
from contextlib import contextmanager
from pathlib import Path
from time import monotonic_ns
from types import SimpleNamespace as NS
from unittest.mock import patch, Mock
import sys
import unittest

# Allows this module to run directly with Blender --python as well as run(context).
_PROJECT = Path(__file__).resolve().parents[2]
if str(_PROJECT) not in sys.path:
    sys.path.insert(0, str(_PROJECT))

import bpy
from bvr_workspatial import app, ui, native_xr
from bvr_workspatial.coordinates import Pose, compose
from bvr_workspatial.tools.stage import capture_grab
from bvr_workspatial.persistence import Persistence
from bvr_workspatial.capture.recorder import CaptureLimits, RecorderState
from bvr_workspatial.capture.schema import (
    CaptureIdentity, Channel, ChannelKind, Observation, Pose as RecordedPose, Validity,
)

ROLE_FIELDS = ("confirm_head", "confirm_left", "confirm_right", "confirm_waist",
               "confirm_left_foot", "confirm_right_foot")


def injected_context():
    settings = NS(profile=native_xr.CANDIDATE_PROFILES[0], manual_unknown=True,
                  **{name: True for name in ROLE_FIELDS})
    state = NS(viewer_pose_location=(0, 0, 0), viewer_pose_rotation=(1, 0, 0, 0),
               viewer_scale=1, navigation_location=(0, 0, 0),
               navigation_rotation=(1, 0, 0, 0), navigation_scale=1)
    return NS(scene=NS(bvr_workspatial=settings),
              window_manager=NS(xr_session_state=state,
                                xr_session_settings=NS(show_custom_overlays=False)))


def injected_snapshot(*, hands=True, running=True, reason="", generation=1,
                      session="software-app-recovery"):
    poses = (("head", Pose()),)
    if hands:
        poses += (("right_hand", Pose((0, 0, 1))), ("left_hand", Pose((5, 0, 1))))
    return NS(session=session, generation=generation, running=running,
              reason=reason, poses=poses, events=(), menus=(),
              timestamp_ns=monotonic_ns())


def injected_application(snapshot=None):
    context = injected_context()
    instance = app.Application(context)
    if snapshot is not None:
        instance.last_native = snapshot
        instance.native_identity = (snapshot.session, snapshot.generation)
        instance.origin_identity = instance._origin()
        instance.xr = NS(poll=lambda: snapshot,
                         stop=lambda: NS(running=False, reason="Cleanup complete"))
    return instance


def authorize(instance, operation="Place"):
    generation = instance.interaction.snapshot.generation
    instance.interaction.released(generation)
    token = instance.interaction.activate("software-uid", "software-revision",
                                         operation, Pose(), generation)
    assert token is not None
    instance.capture_role = "RIGHT"
    instance.gateway = NS(revoke_capture=lambda _token: None,
                          sync_authority=lambda *_args: None)
    return token


@contextmanager
def save_fixture():
    """Restore singleton and ticket ownership after mocked handler calls."""
    instance = NS(immersive=False, persistence=Persistence("software-save-revision"),
                  observe_source_changes=lambda: None)
    queued = []
    fake_bpy = NS(data=NS(filepath="software-only.blend", is_dirty=False),
                  app=NS(timers=NS(register=lambda fn, **_kw: queued.append(fn))))
    with patch.object(app, "_INSTANCE", instance), patch.object(ui, "_SAVE_TICKET", None), \
            patch.object(ui, "bpy", fake_bpy):
        yield instance, queued


@contextmanager
def pending_start_without_state():
    """A valid async startup can precede creation of Blender's XR state."""
    context=injected_context()
    ready_state=context.window_manager.xr_session_state
    context.window_manager.xr_session_state=None
    instance=app.Application(context)
    instance.object_refs={"software-uid":object()}
    class PendingXR:
        def __init__(self,*_args,**_kwargs):
            self.next_snapshot=injected_snapshot(running=False,reason="Waiting for native session startup")
        def start(self):return self.next_snapshot
        def poll(self):return self.next_snapshot
        def stop(self):return NS(running=False,reason="Cleanup complete")
    class NoDrawRenderer:
        def start(self):pass
        def stop(self):pass
        def update(self,*_args):pass
    with patch.object(native_xr,"NativeXR",PendingXR),patch.object(ui,"SpatialRenderer",NoDrawRenderer):
        try:
            instance.start(context)
            yield instance,ready_state
        finally:
            instance.close()


class RecoveryChecks(unittest.TestCase):
    def test_modal_timer_without_timer_attribute_services_once(self):
        instance=NS(_closed=False,tick=Mock(return_value=True))
        operator=NS(_timer=object(),_next_service_ns=0,cleanup=Mock())
        context=NS(area=NS(tag_redraw=Mock()))
        event=NS(type="TIMER") # Blender Event has no public timer member.
        self.assertIn("type",bpy.types.Event.bl_rna.properties)
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"monotonic_ns",return_value=100,create=True):
            result=ui.BVR_OT_start.modal(operator,context,event)
        self.assertEqual(result,{"PASS_THROUGH"})
        instance.tick.assert_called_once()
        context.area.tag_redraw.assert_called_once()
        operator.cleanup.assert_not_called()

    def test_modal_timer_wakeups_respect_monotonic_service_period(self):
        instance=NS(_closed=False,tick=Mock(return_value=True))
        operator=NS(_timer=object(),_next_service_ns=0,cleanup=Mock())
        context=NS(area=None)
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"monotonic_ns",side_effect=(100,200,20_000_100),create=True):
            for _ in range(3):
                self.assertEqual(ui.BVR_OT_start.modal(operator,context,NS(type="TIMER")),{"PASS_THROUGH"})
        self.assertEqual(instance.tick.call_count,2)
        self.assertEqual(operator._next_service_ns,40_000_100)

    def test_modal_non_timer_does_not_service(self):
        instance=NS(_closed=False,tick=Mock())
        operator=NS(_timer=object(),_next_service_ns=0,cleanup=Mock())
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"monotonic_ns",side_effect=AssertionError("Unexpected clock access"),create=True):
            self.assertEqual(ui.BVR_OT_start.modal(operator,NS(area=None),NS(type="MOUSEMOVE")),{"PASS_THROUGH"})
        instance.tick.assert_not_called()

    def test_modal_without_owned_timer_does_not_service(self):
        instance=NS(_closed=False,tick=Mock())
        operator=NS(_timer=None,_next_service_ns=0,cleanup=Mock())
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"monotonic_ns",side_effect=AssertionError("Unexpected clock access"),create=True):
            self.assertEqual(ui.BVR_OT_start.modal(operator,NS(area=None),NS(type="TIMER")),{"PASS_THROUGH"})
        instance.tick.assert_not_called()

    def test_modal_stopped_tick_cleans_up_and_finishes(self):
        instance=NS(_closed=False,tick=Mock(return_value=False))
        operator=NS(_timer=object(),_next_service_ns=0,cleanup=Mock())
        context=NS(area=NS(tag_redraw=Mock()))
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"monotonic_ns",return_value=100,create=True):
            self.assertEqual(ui.BVR_OT_start.modal(operator,context,NS(type="TIMER")),{"FINISHED"})
        operator.cleanup.assert_called_once()
        context.area.tag_redraw.assert_not_called()

    def test_modal_cleanup_removes_only_owned_timer_once(self):
        timer=object()
        wm=NS(event_timer_remove=Mock())
        operator=NS(_timer=timer,_wm=wm,_next_service_ns=77)
        with patch.object(ui,"_ACTIVE_MODAL",operator):
            ui.BVR_OT_start.cleanup(operator)
            ui.BVR_OT_start.cleanup(operator)
            self.assertIsNone(ui._ACTIVE_MODAL)
        wm.event_timer_remove.assert_called_once_with(timer)
        self.assertEqual(operator._next_service_ns,0)

    def test_modal_execute_initializes_deadline_for_owned_timer(self):
        timer=object()
        wm=NS(event_timer_add=Mock(return_value=timer),modal_handler_add=Mock(),event_timer_remove=Mock())
        context=NS(window_manager=wm,window=object())
        instance=NS(start=Mock())
        operator=NS(_timer=None,_wm=None,_next_service_ns=0,report=Mock(),cleanup=Mock())
        with patch.object(app,"_INSTANCE",instance),patch.object(ui,"_ACTIVE_MODAL",None),patch.object(ui,"monotonic_ns",return_value=100,create=True):
            self.assertEqual(ui.BVR_OT_start.execute(operator,context),{"RUNNING_MODAL"})
            self.assertEqual(operator._next_service_ns,20_000_100)
            self.assertIs(ui._ACTIVE_MODAL,operator)
            ui.BVR_OT_start.cleanup(operator)
        wm.event_timer_add.assert_called_once_with(0.02,window=context.window)

    def test_origin_without_session_raises_actionable_error(self):
        instance=injected_application()
        instance.context.window_manager.xr_session_state=None
        with self.assertRaisesRegex(ValueError,"No active VR headset/session"):
            instance._origin()

    def test_pending_start_without_state_waits_without_fabricated_origin(self):
        with pending_start_without_state() as (instance,_ready):
            self.assertIsNone(instance.origin_identity)
            self.assertFalse(instance.last_native.running)
            self.assertIn("Waiting",instance.status)
            self.assertTrue(instance.tick())
            self.assertIsNone(instance.origin_identity)

    def test_pending_start_captures_origin_only_when_session_is_ready(self):
        with pending_start_without_state() as (instance,ready):
            for field in ROLE_FIELDS:setattr(instance.settings(),field,True)
            instance.context.window_manager.xr_session_state=ready
            instance.xr.next_snapshot=injected_snapshot(running=True)
            with patch.object(instance,"invalidate",wraps=instance.invalidate) as invalidated:
                self.assertTrue(instance.tick())
                self.assertEqual(instance.origin_identity,instance._origin())
                self.assertIn("VR running",instance.status)
                invalidated.assert_not_called()
            self.assertTrue(all(not getattr(instance.settings(),field) for field in ROLE_FIELDS))

    def test_pending_without_headset_times_out_and_cleans_up(self):
        with pending_start_without_state() as (instance,_ready):
            instance._startup_deadline_ns=0
            with patch.object(app,"monotonic_ns",return_value=1):
                self.assertFalse(instance.tick())
            self.assertTrue(instance._closed)
            self.assertIsNone(instance.xr)
            self.assertIsNone(instance.renderer)
            self.assertIn("headset/session",instance.status)
            self.assertNotIn("NoneType",instance.status)

    def test_running_snapshot_with_missing_state_stops_cleanly(self):
        instance=injected_application(injected_snapshot())
        instance.context.window_manager.xr_session_state=None
        self.assertFalse(instance.tick())
        self.assertTrue(instance._closed)
        self.assertIsNone(instance.xr)
        self.assertIn("No active VR headset/session",instance.status)

    def test_other_controller_release_cannot_apply_owner_capture(self):
        instance = injected_application()
        token = authorize(instance)
        writes = []
        instance.gateway.commit = lambda request: (
            writes.append(request) or NS(applied=True, reason="software receipt"))
        instance.command("SELECT", "LEFT", edge="RELEASE")
        self.assertEqual(writes, [])
        self.assertEqual(instance.role, "RIGHT")
        self.assertEqual(instance.interaction.snapshot.capture.token, token)
        instance.command("SELECT", "RIGHT", edge="RELEASE")
        instance.command("SELECT", "RIGHT", edge="RELEASE")
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0].token, token)

    def test_unrelated_menu_event_does_not_swap_camera_input(self):
        native = injected_snapshot()
        instance = injected_application(native)
        instance.mode = "CAMERA"
        instance.mapping = Pose((1, 0, 0))
        instance.calibrated_role = "RIGHT"
        before = compose(instance._hand(), instance.mapping)
        instance.command("PRECISION", "LEFT", edge="RELEASE")
        instance.command("PRECISION", "LEFT", edge="PRESS")
        self.assertEqual(instance.role, "RIGHT")
        self.assertEqual(compose(instance._hand(), instance.mapping), before)

    def test_missing_camera_hand_interrupts_take_with_explicit_gap(self):
        native = injected_snapshot(hands=False)
        instance = injected_application(native)
        instance.mode = "CAMERA"
        instance.mapping = Pose()
        instance.calibrated_role = "RIGHT"
        identity = CaptureIdentity("software-revision", native.generation, 0,
                                   native.session, "software-calibration",
                                   instance.origin_identity)
        channel = Channel("object", ChannelKind.SOLVED, "camera", units="scene-units",
                          reference_frame=identity.reference_frame,
                          calibration_id=identity.calibration_id)
        token = instance.recorder.arm((channel,), identity,
                                      CaptureLimits(20, 1_000_000_000, 100_000, 2, 1_000_000))
        when = monotonic_ns()
        instance.recorder.start(token, when, identity)
        instance.recorder.append(token, Observation("object", when,
                                RecordedPose((0, 0, 0), (1, 0, 0, 0)),
                                validity=Validity.UNKNOWN), identity)
        self.assertTrue(instance.tick())
        self.assertIs(instance.recorder.state, RecorderState.REVIEW)
        self.assertIsNone(instance.mapping)
        self.assertEqual(len(instance.recorder.take.gaps), 1)
        self.assertIn("Selected controller pose unavailable",
                      instance.recorder.take.gaps[0].reason)
        self.assertEqual(instance.recorder.sample_count, 1)

    def test_stationary_aim_keeps_a_valid_capture(self):
        native = injected_snapshot()
        instance = injected_application(native)
        token = authorize(instance, "Aim")
        hand = dict(native.poses)["right_hand"]
        instance.grab = capture_grab(Pose(), hand, 1)
        self.assertTrue(instance.tick())
        capture = instance.interaction.snapshot.capture
        self.assertIsNotNone(capture)
        self.assertEqual(capture.token, token)
        self.assertIsInstance(capture.preview_pose, Pose)
        self.assertIsInstance(instance.preview, Pose)

    def test_rejected_native_start_does_not_enter_live_state(self):
        class RejectedXR:
            def __init__(self, *_args, **_kwargs):
                pass
            def start(self):
                return injected_snapshot(running=False,
                                         reason="Another native XR session is running")
            def stop(self):
                return NS(running=False, reason="Cleanup complete")
        instance = injected_application()
        instance.object_refs = {"software-uid": object()}
        with patch.object(native_xr, "NativeXR", RejectedXR):
            with self.assertRaisesRegex(ValueError, "Another native XR session"):
                instance.start(instance.context)
        self.assertIsNone(instance.xr)
        self.assertIsNone(instance.renderer)
        self.assertTrue(instance._closed)

    def test_new_session_resets_event_serial_and_role_confirmations(self):
        class PendingXR:
            def __init__(self, *_args, **_kwargs):
                pass
            def start(self):
                return injected_snapshot(running=False,
                                         reason="Waiting for native session startup")
            def stop(self):
                return NS(running=False, reason="Cleanup complete")
        class NoDrawRenderer:
            def start(self):
                pass
            def stop(self):
                pass
        instance = injected_application()
        instance.object_refs = {"software-uid": object()}
        instance.last_serial = 99
        with patch.object(native_xr, "NativeXR", PendingXR), \
                patch.object(ui, "SpatialRenderer", NoDrawRenderer):
            try:
                instance.start(instance.context)
                self.assertEqual(instance.last_serial, -1)
                self.assertFalse(instance._closed)
                self.assertTrue(all(not getattr(instance.settings(), name)
                                    for name in ROLE_FIELDS))
            finally:
                instance.close()

    def test_cleanup_retry_retains_handle_then_releases_on_success(self):
        class RetryXR:
            def __init__(self):
                self.calls = 0
            def stop(self):
                self.calls += 1
                return NS(running=self.calls == 1,
                          reason="Cleanup requires retry" if self.calls == 1
                          else "Cleanup complete")
        instance = injected_application()
        owned = RetryXR()
        instance.xr = owned
        instance.last_native = NS(running=True)
        with self.assertRaisesRegex(RuntimeError, "cleanup incomplete"):
            instance.close()
        self.assertIs(instance.xr, owned)
        self.assertTrue(instance.immersive)
        instance.close()
        self.assertEqual(owned.calls, 2)
        self.assertIsNone(instance.xr)
        self.assertFalse(instance.immersive)

    def test_failed_save_clears_owned_ticket_and_allows_retry(self):
        self.assertTrue(any(collection is bpy.app.handlers.save_post_fail
                            for collection, _callback in ui._HANDLERS))
        with save_fixture() as (instance, _queued):
            ui._save_pre(None)
            failed = instance.persistence._save_ticket
            self.assertIsNotNone(failed)
            ui._save_fail(None)
            self.assertIsNone(instance.persistence._save_ticket)
            self.assertIsNone(ui._SAVE_TICKET)
            self.assertIsNone(instance.persistence.snapshot.saved_revision)
            ui._save_pre(None)
            self.assertIsNotNone(instance.persistence._save_ticket)
            self.assertNotEqual(instance.persistence._save_ticket, failed)
            ui._save_fail(None)

    def test_overlapping_save_rejects_stale_confirmation_only(self):
        with save_fixture() as (instance, queued):
            ui._save_pre(None)
            ui._save_post(None)
            first = instance.persistence._save_ticket
            ui._save_pre(None)
            second = instance.persistence._save_ticket
            self.assertNotEqual(first, second)
            self.assertEqual(len(queued), 1)
            queued[0]()
            self.assertEqual(instance.persistence._save_ticket, second)
            self.assertEqual(ui._SAVE_TICKET, second)
            self.assertIsNone(instance.persistence.snapshot.saved_revision)
            ui._save_post(None)
            self.assertEqual(len(queued), 2)
            queued[1]()
            self.assertIsNone(instance.persistence._save_ticket)
            self.assertIsNone(ui._SAVE_TICKET)
            self.assertEqual(instance.persistence.snapshot.saved_revision,
                             instance.persistence.snapshot.revision)


    def test_navigation_capture_and_calibration_locks(self):
        instance=injected_application()
        self.assertFalse(instance.navigation_locked())
        instance.mapping=Pose()
        self.assertTrue(instance.navigation_locked())
        instance.mapping=None
        authorize(instance)
        self.assertTrue(instance.navigation_locked())
        instance.cancel()
        self.assertFalse(instance.navigation_locked())
        instance.recorder.state=RecorderState.ARMED
        self.assertTrue(instance.navigation_locked())
        instance.recorder.state=RecorderState.IDLE
        instance.performer=object()
        self.assertTrue(instance.navigation_locked())

    def test_navigation_writes_only_viewer_origin_and_keeps_roles(self):
        from bvr_workspatial.navigation import NavInput
        snapshot=injected_snapshot()
        snapshot.navigation=NavInput(right_x=1)
        snapshot.aims=()
        instance=injected_application(snapshot)
        before=instance.origin_identity
        source_objects=len(bpy.data.objects)
        self.assertTrue(instance._navigate_view(snapshot))
        self.assertNotEqual(instance.origin_identity,before)
        self.assertTrue(instance.settings().confirm_left)
        self.assertEqual(source_objects,len(bpy.data.objects))
        self.assertEqual(instance.origin_identity,instance._origin())

    def test_navigation_lock_does_not_write_origin(self):
        from bvr_workspatial.navigation import NavInput
        snapshot=injected_snapshot();snapshot.navigation=NavInput(right_x=1);snapshot.aims=()
        instance=injected_application(snapshot);instance.mapping=Pose()
        before=instance._origin()
        self.assertFalse(instance._navigate_view(snapshot))
        self.assertEqual(before,instance._origin())
        self.assertEqual(instance.mapping,Pose())

    def test_teleport_uses_geometry_and_rejects_steep_surfaces(self):
        from mathutils import Vector
        instance=injected_application()
        instance.context.evaluated_depsgraph_get=lambda: None
        hit=(True,Vector((2,3,0)),Vector((0,0,1)),0,None,None)
        instance.context.scene.ray_cast=lambda *a,**kw: hit
        self.assertEqual(instance._navigation_target(Pose((0,0,1)),1),(2,3,0))
        hit=(True,Vector((2,3,0)),Vector((1,0,0)),0,None,None)
        self.assertIsNone(instance._navigation_target(Pose((0,0,1)),1))
        hit=(False,Vector(),Vector(),0,None,None)
        self.assertEqual(instance._navigation_target(Pose((0,0,1)),1),(0,0,0))
        self.assertIsNone(instance._navigation_target(None,1))

    def test_navigation_fields_match_real_blender_rna(self):
        for name in ("navigation_location","navigation_rotation","navigation_scale"):
            self.assertFalse(bpy.types.XrSessionState.bl_rna.properties[name].is_readonly)
        for name in ("controller_aim_location_get","controller_aim_rotation_get"):
            self.assertIn(name,bpy.types.XrSessionState.bl_rna.functions)


    def test_navigation_disabled_preserves_edit_input_and_origin(self):
        from bvr_workspatial.navigation import NavInput
        snapshot=injected_snapshot();snapshot.navigation=NavInput(left_y=1);snapshot.aims=()
        instance=injected_application(snapshot);instance.settings().navigation_enabled=False
        before=instance._origin()
        self.assertFalse(instance._navigate_view(snapshot))
        self.assertEqual(instance._origin(),before)


def run(context):
    """Root runner entry. All XR/application scenes here are injected namespaces."""
    # Accept Blender context for runner compatibility; never invoke its native XR operator.
    if context is None:
        raise ValueError("Blender runner context required")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(RecoveryChecks)
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise AssertionError("Application recovery software regressions failed")
    return {"software_checks": result.testsRun, "all_passed": True,
            "xr_session_started": False, "headset_tested": False}


if __name__ == "__main__":
    print(run(bpy.context))
