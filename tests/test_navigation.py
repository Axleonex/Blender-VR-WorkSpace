"""Deterministic locomotion checks; no headset qualification."""
import unittest
from bvr_workspatial.navigation import Navigation, NavInput
from bvr_workspatial.coordinates import Pose

class NavigationTests(unittest.TestCase):
    def step(self,n,inputs=NavInput(),**kw):
        return n.step(inputs, Pose(), Pose((0,0,1.6),(0.7071067812,0.7071067812,0,0)),
                      {"LEFT":Pose((0,0,1)),"RIGHT":Pose((0,0,1))},
                      timestamp_ns=kw.pop("time",1_000_000_000), units=1, **kw)
    def test_idle_does_not_move(self):
        self.assertFalse(self.step(Navigation()).changed)
    def test_movement_uses_elapsed_time(self):
        n=Navigation();self.step(n)
        r=self.step(n,NavInput(left_y=1),time=1_100_000_000)
        self.assertAlmostEqual(r.pose.position[1],.15)
    def test_diagonal_speed_is_bounded(self):
        n=Navigation();self.step(n)
        r=self.step(n,NavInput(left_y=1,left_x=1),time=1_100_000_000)
        self.assertAlmostEqual(sum(x*x for x in r.pose.position)**.5,.15)
    def test_stall_does_not_jump(self):
        n=Navigation();self.step(n)
        self.assertFalse(self.step(n,NavInput(left_y=1),time=9_000_000_000).changed)
    def test_snap_turn_waits_for_neutral(self):
        n=Navigation();r=self.step(n,NavInput(right_x=1))
        self.assertTrue(r.changed)
        self.assertFalse(self.step(n,NavInput(right_x=1),time=1_020_000_000).changed)
        self.step(n,time=1_040_000_000)
        self.assertTrue(self.step(n,NavInput(right_x=-1),time=1_060_000_000).changed)
    def test_menu_blocks_movement(self):
        n=Navigation();self.step(n)
        self.assertFalse(self.step(n,NavInput(left_y=1,menu_left=True),time=1_020_000_000).changed)
    def test_capture_lock_requires_neutral_after_unlock(self):
        n=Navigation();self.step(n,NavInput(left_y=1),locked=True)
        self.assertFalse(self.step(n,NavInput(left_y=1),time=1_020_000_000).changed)
        self.step(n,time=1_040_000_000)
        self.assertTrue(self.step(n,NavInput(left_y=1),time=1_060_000_000).changed)
    def test_teleport_commits_on_release(self):
        n=Navigation();r=self.step(n,NavInput(right_y=1),target=(2,3,0))
        self.assertFalse(r.changed);self.assertTrue(r.beam)
        r=self.step(n,time=1_020_000_000,target=(2,3,0))
        self.assertEqual(r.pose.position,(2,3,0));self.assertTrue(r.changed)
    def test_missing_destination_never_teleports(self):
        n=Navigation();self.step(n,NavInput(right_y=1))
        self.assertFalse(self.step(n,time=1_020_000_000).changed)
    def test_lock_cancels_teleport_without_release_commit(self):
        n=Navigation();self.step(n,NavInput(right_y=1),target=(2,3,0))
        self.step(n,locked=True,time=1_020_000_000)
        self.assertFalse(self.step(n,time=1_040_000_000).changed)
    def test_world_grab_moves_opposite_hand(self):
        n=Navigation();self.step(n,NavInput(grab_left=True))
        r=n.step(NavInput(grab_left=True),Pose(),Pose((0,0,1.6)),
                 {"LEFT":Pose((.25,0,1))},timestamp_ns=1_020_000_000,units=1)
        self.assertEqual(r.pose.position,(-.25,0,0))
    def test_missing_hand_cancels_world_grab(self):
        n=Navigation();self.step(n,NavInput(grab_left=True))
        r=n.step(NavInput(grab_left=True),Pose(),Pose(),{},timestamp_ns=1_020_000_000,units=1)
        self.assertFalse(r.changed)
    def test_invalid_input_rejected(self):
        with self.assertRaises(ValueError): NavInput(left_y=float("nan"))
    def test_left_handed_teleport(self):
        n=Navigation();self.step(n,NavInput(left_y=1),target=(1,2,0),primary="LEFT")
        self.assertTrue(self.step(n,time=1_020_000_000,target=(1,2,0),primary="LEFT").changed)

    def test_world_grab_feedback_does_not_accumulate_drift(self):
        n=Navigation();self.step(n,NavInput(grab_left=True))
        r=n.step(NavInput(grab_left=True),Pose((-.25,0,0)),Pose(),
                 {"LEFT":Pose((0,0,1))},timestamp_ns=1_020_000_000,units=1)
        self.assertEqual(r.pose.position,(-.25,0,0));self.assertFalse(r.changed)
    def test_physical_movement_scale_applied_once(self):
        n=Navigation();self.step(n)
        r=n.step(NavInput(left_y=1),Pose(),Pose((0,0,1.6),(.7071067812,.7071067812,0,0)),
                 {},timestamp_ns=1_100_000_000,units=100)
        self.assertAlmostEqual(r.pose.position[1],15)
    def test_turn_preserves_floor_height_and_pivots_about_viewer(self):
        n=Navigation()
        r=n.step(NavInput(right_x=1),Pose((0,0,3)),Pose((2,0,4.6)),{},timestamp_ns=1,units=1)
        self.assertEqual(r.pose.position[2],3)
        self.assertAlmostEqual(sum((r.pose.position[i]-(2,0,3)[i])**2 for i in range(3)),4)
    def test_teleport_backwards_cancels(self):
        n=Navigation();self.step(n,NavInput(right_y=1),target=(2,3,0))
        self.assertFalse(self.step(n,NavInput(right_y=-1),time=1_020_000_000).changed)
        self.assertFalse(self.step(n,time=1_040_000_000).changed)
