import unittest
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.studio_ui import Panel,GROUPS


class PaletteTests(unittest.TestCase):
    def test_each_control_raycast(self):
        panel=Panel()
        for name in GROUPS:
            panel.show(name)
            for label,x,y,w,h in panel.boxes():
                with self.subTest(page=name,control=label):
                    self.assertEqual(panel.point(Pose(),Pose((x,y,0)),1.),label)

    def test_ray_behind_and_closed(self):
        panel=Panel()
        panel.show('Review')
        self.assertFalse(panel.point(Pose(),Pose((0,0,-2)),1))
        panel.hide()
        self.assertFalse(panel.point(Pose(),Pose(),1))

    def test_review_cannot_switch(self):
        panel=Panel()
        panel.show('Review')
        self.assertEqual(set(k[0] for k in panel.boxes()),{'Apply','Cancel','Audition'})

    def test_pin_and_recenter(self):
        p=Panel()
        p.show("Home")
        p.moving=True
        p.point(Pose(),Pose((.1,.1,0)),1)
        self.assertTrue(p.pinned)
        previous=p.anchor
        p.moving=False
        p.show("Project")
        p.point(Pose((1,0,0)),None,1)
        self.assertEqual(p.anchor,previous)
        p.pinned=False
        p.show("Home")
        p.point(Pose((1,0,0)),None,1)
        self.assertNotEqual(p.anchor,previous)

    def test_no_overlapping_boxes(self):
        p=Panel()
        for name in GROUPS:
            p.show(name)
            boxes=list(p.boxes())
            for i,(label,x,y,w,h) in enumerate(boxes):
                for other,u,v,a,b in boxes[:i]:
                    self.assertTrue(abs(x-u)>=w+a or abs(y-v)>=h+b,(name,label,other))
