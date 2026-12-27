import unittest
from bvr_workspatial.tools.shape import displacement, extrusion_count, append_point
from bvr_workspatial.tools.key_poses import pair
from bvr_workspatial.coordinates import Pose


class ShapeChecks(unittest.TestCase):
    def test_budget(self):
        self.assertEqual(extrusion_count(8,4,.25),12)
        for values in ((9999,4,.1),(6,1,.1),(8,4,float('nan')),(8,4,0)):
            with self.assertRaises(ValueError):
                extrusion_count(*values)

    def test_smooth_local_dab(self):
        result = displacement([(0,0,0),(.5,0,0),(1,0,0),(3,2,1)],(0,0,0),(0,0,1),1,1)
        self.assertEqual(result,((0,(0,0,1)),(1,(.5,0,.5625))))

    def test_dab_limit(self):
        with self.assertRaises(ValueError):
            displacement([(0,0,0)]*2049,(0,0,0),(0,0,1),1,1)

    def test_stroke_filter(self):
        points = []
        for x in (0,.0001,.5):
            append_point(points,(x,0,0),.01)
        self.assertEqual(len(points),2)
        with self.assertRaises(ValueError):
            append_point(points,(0,0,float('inf')),.1)
        self.assertFalse(append_point(points*256,(1,1,0),.01))

    def test_two_keys(self):
        with self.assertRaises(ValueError):
            pair(Pose(),None)
        a,b = pair(Pose(),Pose((0,1,0),(-1,0,0,0)))
        self.assertEqual((a[0],b[0]),(1,25))
        self.assertEqual(a[1].rotation,b[1].rotation)
