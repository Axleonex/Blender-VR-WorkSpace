import math
import unittest
from unittest.mock import patch
from bvr_workspatial.coordinates import Pose,compose
from bvr_workspatial.puppetry.rig_adapter import reference_contract
from bvr_workspatial.mocap.live_solver import SixPointSolver,SolverSettings


def roles(contract):
    return {role:contract.by_name[name].rest_pose for role,name in contract.role_bones}


class LiveSolverTests(unittest.TestCase):
    def setUp(self):
        # Functional math checks must not depend on host scheduling.
        clock=patch("bvr_workspatial.mocap.live_solver.perf_counter_ns",return_value=0)
        clock.start();self.addCleanup(clock.stop)
        self.contract=reference_contract();self.poses=roles(self.contract)
    def solve(self,poses=None,settings=None):
        solver=SixPointSolver(self.contract,settings or SolverSettings())
        return solver.solve(poses or self.poses,binding_identity="b",calibration_id="c",observation_ns=1)
    def test_complete_rest_frame_has_normalized_poses_and_distinct_labels(self):
        frame=self.solve()
        self.assertEqual(len(frame.armature_poses),16)
        labels=dict(frame.classifications)
        self.assertEqual(labels["head"],"measured-target")
        self.assertEqual(labels["left_forearm"],"inferred-IK")
        self.assertEqual(labels["spine"],"inferred-spine")
        for name,pose in frame.basis_poses:
            self.assertAlmostEqual(sum(v*v for v in pose.rotation),1)
            self.assertTrue(all(math.isfinite(v) for v in pose.position))
    def test_analytic_limb_lengths_are_preserved(self):
        poses=dict(self.poses);poses["left_hand"]=Pose((-.5,-.15,1.3),poses["left_hand"].rotation)
        poses["left_foot"]=Pose((-.15,.2,.15),poses["left_foot"].rotation)
        solved=dict(self.solve(poses).armature_poses)
        for first,second in (("left_upper_arm","left_forearm"),("left_forearm","left_hand"),
                             ("left_thigh","left_shin"),("left_shin","left_foot")):
            self.assertAlmostEqual(math.dist(solved[first].position,solved[second].position),self.contract.by_name[first].length,places=6)
    def test_unreachable_targets_label_clamp_not_measurement(self):
        poses=dict(self.poses);poses["right_hand"]=Pose((20,0,20))
        frame=self.solve(poses)
        self.assertIn("right_hand",frame.reach_clamped)
        self.assertEqual(dict(frame.classifications)["right_hand"],"inferred-reach-clamp")
        self.assertLess(math.dist(dict(frame.armature_poses)["right_upper_arm"].position,
                                  dict(frame.armature_poses)["right_hand"].position),.571)
    def test_optional_floor_is_inferred_solve_policy(self):
        poses=dict(self.poses);poses["left_foot"]=Pose((-.1,0,-.2))
        frame=self.solve(poses,SolverSettings(foot_floor=0))
        self.assertIn("left_foot",frame.reach_clamped)
        self.assertIn("inferred",dict(frame.classifications)["left_foot"])
    def test_global_turn_tracks_root_and_targets(self):
        angle=math.pi/4
        turn=Pose((1,2,0),(math.cos(angle),0,0,math.sin(angle)))
        frame=self.solve({role:compose(turn,pose) for role,pose in self.poses.items()})
        self.assertEqual(dict(frame.armature_poses)["root"],compose(turn,self.poses["waist"]))
        for role in ("head","left_hand","right_hand"):
            self.assertLess(math.dist(dict(frame.armature_poses)[role].position,
                                      compose(turn,self.poses[role]).position),1e-5)
    def test_missing_role_and_degenerate_body_are_rejected(self):
        poses=dict(self.poses);poses.pop("waist")
        with self.assertRaises(ValueError):self.solve(poses)
        poses=dict(self.poses);poses["head"]=poses["waist"]
        with self.assertRaises(ValueError):self.solve(poses)
    def test_stale_time_and_changed_calibration_rejected(self):
        solver=SixPointSolver(self.contract)
        solver.solve(self.poses,binding_identity="b",calibration_id="c",observation_ns=10)
        with self.assertRaises(ValueError):solver.solve(self.poses,binding_identity="b",calibration_id="c",observation_ns=10)
        with self.assertRaises(ValueError):solver.solve(self.poses,binding_identity="b",calibration_id="changed",observation_ns=11)
    def test_overbudget_solve_never_publishes_frame(self):
        solver=SixPointSolver(self.contract,SolverSettings(max_solve_ns=1))
        # Exercise the unchanged real guard with explicit elapsed time.
        with patch("bvr_workspatial.mocap.live_solver.perf_counter_ns",side_effect=(0,2)):
            with self.assertRaises(RuntimeError):solver.solve(self.poses,binding_identity="b",calibration_id="c",observation_ns=1)
        self.assertIsNone(solver.last_frame)
