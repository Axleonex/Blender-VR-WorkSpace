import unittest
from math import pi
from bvr_workspatial.coordinates import Pose,rotate_vector
from bvr_workspatial.precision import *

class PrecisionTests(unittest.TestCase):
    def test_units_and_range(self):
        self.assertEqual(scalar_entry(15,"cm",100,0,100),15)
        self.assertEqual(scalar_entry(-10,"mm",100,-10,10),-1)
        for args in [(1,"ft",1,0,10),(11,"m",1,0,10),(float("nan"),"m",1,0,10)]:
            with self.assertRaises(ValueError):scalar_entry(*args)
        with self.assertRaises(ValueError):meters_to_scene(1,0)

    def test_steps_and_axes(self):
        self.assertEqual(StepSelection([0.1,1],1).value,1)
        with self.assertRaises(ValueError):StepSelection([0])
        with self.assertRaises(ValueError):StepSelection([1],1)
        p=translation_nudge(Pose((1,2,3)),1,-1,0.1)
        self.assertEqual(p.position,(1,1.9,3))
        self.assertEqual(p.rotation,Pose().rotation)
        r=rotation_nudge(Pose(),2,1,pi/2)
        v=rotate_vector(r.rotation,(1,0,0))
        self.assertAlmostEqual(v[0],0);self.assertAlmostEqual(v[1],1)

    def test_repeat_release_stall_and_clock(self):
        r=NudgeRepeater(0.5,0.1)
        self.assertTrue(r.press(0));self.assertFalse(r.press(0.1))
        self.assertFalse(r.poll(0.49));self.assertTrue(r.poll(0.5))
        self.assertTrue(r.poll(100));self.assertFalse(r.poll(100))
        r.release();self.assertFalse(r.poll(101))
        with self.assertRaises(ValueError):r.poll(100)

if __name__=="__main__":unittest.main()
