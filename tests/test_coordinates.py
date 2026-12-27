import unittest, random
from math import pi, sin, cos
from dataclasses import FrozenInstanceError
from bvr_workspatial.coordinates import *

class CoordinatesTests(unittest.TestCase):
    def assertVector(self,a,b):
        for x,y in zip(a,b):self.assertAlmostEqual(x,y,places=9)

    def test_identity_inverse_and_composition(self):
        rng=random.Random(23)
        for _ in range(100):
            p=Pose(tuple(rng.uniform(-3,3) for _ in range(3)),tuple(rng.uniform(-1,1) for _ in range(4)))
            v=tuple(rng.uniform(-10,10) for _ in range(3))
            self.assertVector(transform_point(inverse(p),transform_point(p,v)),v)
            self.assertVector(compose(p,inverse(p)).position,(0,0,0))
            self.assertVector(rotate_vector(compose(p,inverse(p)).rotation,v),v)

    def test_quaternion_and_immutability(self):
        p=Pose([1,2,3],[2,0,0,0])
        self.assertEqual(p.rotation,(1,0,0,0))
        self.assertIsInstance(p.position,tuple)
        # Finite but extreme magnitudes normalize without overflow/underflow.
        for magnitude in (1e308,1e-308):
            self.assertEqual(Pose(rotation=(magnitude,0,0,0)).rotation,(1,0,0,0))
        with self.assertRaises(FrozenInstanceError):p.position=(0,0,0)
        for p,q in [((float("nan"),0,0),(1,0,0,0)),((0,0,0),(0,0,0,0)),((0,0,0),(1,2,3,float("inf")))]:
            with self.assertRaises(ValueError):Pose(p,q)

    def test_calibration_requires_immutable_inputs(self):
        with self.assertRaises(ValueError):Calibration(origin_id=["mutable"])
        with self.assertRaises(TypeError):Calibration(tool_offset={})

    def test_known_rotation(self):
        p=Pose((10,0,0),(cos(pi/4),0,0,sin(pi/4)))
        self.assertVector(transform_point(p,(1,0,0)),(10,1,0))

    def test_metric_offset_conversion_once(self):
        c=Calibration(Pose((10,0,0)),100,Pose((0,0,0.2)),"origin")
        self.assertVector(c.map_pose(Pose((1,0,0))).position,(110,0,20))
        for viewer_scale in (0.1,10.0):
            # Viewer scale belongs to UI, not calibrated object coordinates.
            self.assertVector(c.map_pose(Pose((1,0,0))).position,(110,0,20))
            self.assertAlmostEqual(physical_size_in_scene(0.02,viewer_scale,100),2*viewer_scale)

if __name__=="__main__":unittest.main()
