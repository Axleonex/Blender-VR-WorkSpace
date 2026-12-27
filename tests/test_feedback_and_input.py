import unittest
from bvr_workspatial.spatial_feedback import Proxy, PreparedPicking, Feedback
from bvr_workspatial.xr_adapter import EdgeNormalizer, COMMANDS, CANDIDATE_PROFILES, menu_commands


class FeedbackInput(unittest.TestCase):
    def test_prepared_nearest_pick_and_range(self):
        picking = PreparedPicking((Proxy("far", "r1", (0, 0, -4), 0.5),
                                   Proxy("near", "r2", (0, 0, -2), 0.5)), 2)
        before = picking.proxies
        hit = picking.pick((0, 0, 0), (0, 0, -2), 10)
        self.assertEqual(hit.source_id, "near")
        self.assertAlmostEqual(hit.distance, 1.5)
        self.assertIsNone(picking.pick((0, 0, 0), (0, 0, -1), 1))
        self.assertIs(picking.proxies, before)

    def test_duplicate_capacity_bad_ray_rejected(self):
        proxy = Proxy("source", "rev", (0, 0, 0), 1)
        with self.assertRaises(ValueError):
            PreparedPicking((proxy, proxy), 2)
        with self.assertRaises(ValueError):
            PreparedPicking((proxy,), 0)
        with self.assertRaises(ValueError):
            PreparedPicking((proxy,), 1).pick((0, 0, 0), (0, 0, 0), 1)

    def test_same_snapshot_both_eyes(self):
        f = Feedback("session", 1, "SUSPENDED", unsupported=("validity",))
        self.assertIs(f.for_eye("LEFT"), f.for_eye("RIGHT"))

    def test_held_on_new_session_cannot_press_and_no_repeat(self):
        n = EdgeNormalizer()
        args = ("session", 1, CANDIDATE_PROFILES[0])
        n.reset(*args)
        self.assertEqual(n.observe(*args, 1, (("LEFT", "APPLY", True),)), ())
        release = n.observe(*args, 2, (("LEFT", "APPLY", False),))
        self.assertEqual(release[0].edge, "RELEASE")
        press = n.observe(*args, 3, (("LEFT", "APPLY", True),))
        self.assertEqual(press[0].edge, "PRESS")
        self.assertEqual(n.observe(*args, 4, (("LEFT", "APPLY", True),)), ())
        n.reset("next", 2, args[2])
        self.assertEqual(n.observe("next", 2, args[2], 5, (("LEFT", "APPLY", True),)), ())

    def test_missing_input_is_not_fake_release(self):
        n = EdgeNormalizer()
        args = ("s", 1, CANDIDATE_PROFILES[0])
        n.reset(*args)
        n.observe(*args, 1, (("LEFT", "START", False),))
        self.assertEqual(len(n.observe(*args, 2, (("LEFT", "START", True),))), 1)
        self.assertEqual(n.observe(*args, 3, ()), ())
        self.assertEqual(n.observe(*args, 4, (("LEFT", "START", True),)), ())

    def test_atomic_validation_and_monotonic(self):
        n = EdgeNormalizer()
        args = ("s", 1, CANDIDATE_PROFILES[0])
        n.reset(*args)
        with self.assertRaises(ValueError):
            n.observe(*args, 1, (("LEFT", "START", False), ("LEFT", "START", True)))
        self.assertEqual(n.last_observation_ns, -1)
        n.observe(*args, 1, (("LEFT", "START", False),))
        with self.assertRaises(ValueError):
            n.observe(*args, 1, (("LEFT", "START", True),))

    def test_malformed_and_stale_identity_cannot_change_authority(self):
        n = EdgeNormalizer()
        n.reset("active", 2, CANDIDATE_PROFILES[0])
        n.observe("active", 2, CANDIDATE_PROFILES[0], 1, (("LEFT", "APPLY", False),))
        before = (n.identity, dict(n.held), set(n.released), n.last_observation_ns)
        for generation in (1, 3):
            with self.assertRaises(ValueError):
                n.observe("active", generation, CANDIDATE_PROFILES[0], 2,
                          (("LEFT", "invalid", False),))
            self.assertEqual(
                (n.identity, n.held, n.released, n.last_observation_ns), before)
        with self.assertRaises(ValueError):
            n.reset("active", 1, CANDIDATE_PROFILES[0])

    def test_snapshot_generator_and_proxy_generator_are_bounded(self):
        n = EdgeNormalizer()
        n.reset("s", 1, CANDIDATE_PROFILES[0])
        def endless():
            while True:
                yield ("LEFT", "APPLY", False)
        with self.assertRaisesRegex(ValueError, "capacity"):
            n.observe("s", 1, CANDIDATE_PROFILES[0], 1, endless())
        def proxies():
            while True:
                yield Proxy("id", "rev", (0, 0, 0), 1)
        with self.assertRaises(ValueError):
            PreparedPicking(proxies(), 2)

    def test_immutable_feedback_and_large_ray_direction(self):
        labels = ["unsupported"]
        feedback = Feedback("s", 1, "IDLE", unsupported=labels)
        labels.append("changed")
        self.assertEqual(feedback.unsupported, ("unsupported",))
        with self.assertRaises(ValueError):
            Feedback("s", 1, "IDLE", preview={})
        picking = PreparedPicking((Proxy("id", "rev", (5, 0, 0), 1),), 1)
        normal = picking.pick((0, 0, 0), (1, 0, 0), 10)
        large = picking.pick((0, 0, 0), (1e308, 0, 0), 10)
        self.assertEqual(normal, large)

    def test_candidate_command_catalog_covers_either_role(self):
        for profile in CANDIDATE_PROFILES:
            for role in ("LEFT", "RIGHT"):
                self.assertEqual(set(menu_commands(role, profile)), set(COMMANDS))
        with self.assertRaises(ValueError):
            menu_commands("LEFT", "unknown")


if __name__ == "__main__":
    unittest.main()
