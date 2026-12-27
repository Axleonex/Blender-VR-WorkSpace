import unittest
from math import pi, sin, cos
from bvr_workspatial.coordinates import Pose, rotate_vector
from bvr_workspatial.tools.stage import place,aim,capture_grab,free_grab

class StageTests(unittest.TestCase):
    def assertVector(self,a,b):
        for x,y in zip(a,b):self.assertAlmostEqual(x,y,places=9)

    def test_place_preserves_rotation(self):
        initial=Pose((1,2,3),(cos(pi/4),0,sin(pi/4),0))
        p=place(initial,(4,5,6))
        self.assertEqual(p.position,(4,5,6));self.assertEqual(p.rotation,initial.rotation)

    def test_aim_forward_up_and_position(self):
        p=Pose((1,2,3))
        for target in [(1,2,2),(1,2,4),(2,2,3),(0,2,3),(3,4,5)]:
            a=aim(p,target)
            self.assertEqual(a.position,p.position)
            d=tuple(t-s for t,s in zip(target,p.position))
            n=sum(x*x for x in d)**0.5
            self.assertVector(rotate_vector(a.rotation,(0,0,-1)),tuple(x/n for x in d))
        self.assertVector(rotate_vector(aim(p,(1,2,2)).rotation,(0,1,0)),(0,1,0))

    def test_degenerate_aim_rejected(self):
        with self.assertRaises(ValueError):aim(Pose(),(0,0,0))
        with self.assertRaises(ValueError):aim(Pose(),(0,1,0))
        with self.assertRaises(ValueError):aim(Pose(),(float("inf"),0,0))

    def test_free_grab_relative_offset_and_gain(self):
        initial=Pose((2,0,0))
        ref=capture_grab(initial,Pose((1,0,0)))
        self.assertVector(free_grab(ref,Pose((1,0,0))).position,initial.position)
        out=free_grab(ref,Pose((1,0,0),(cos(pi/4),0,0,sin(pi/4))))
        self.assertVector(out.position,(1,1,0))
        self.assertVector(rotate_vector(out.rotation,(1,0,0)),(0,1,0))
        self.assertVector(free_grab(capture_grab(initial,Pose((1,0,0)),2),Pose((3,0,0))).position,(6,0,0))

if __name__=="__main__":unittest.main()
