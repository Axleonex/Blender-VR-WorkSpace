import unittest
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.puppetry.mapping import TargetMapping,MappingIdentity
from bvr_workspatial.puppetry.rig_adapter import reference_contract
from bvr_workspatial.tools.puppet import PuppetSession
from bvr_workspatial.capture.schema import CaptureIdentity,Validity,Gap
from dataclasses import replace


def puppet():
    contract=reference_contract();mid=MappingIdentity("s","o",contract.fingerprint,"p")
    mappings=tuple(TargetMapping.capture(mid,side+"_hand",side+"_hand",Pose(),Pose(),Pose())
                   for side in ("left","right"))
    identity=CaptureIdentity("r",1,0,"runtime","cal","o")
    return PuppetSession(mappings,identity,contract=contract)


class PuppetPassTests(unittest.TestCase):
    def test_left_and_right_sequential_passes_preserve_unselected_channels(self):
        p=puppet()
        p.update({"left_hand":Pose(),"right_hand":Pose()},100)
        p.arm();p.start(150);p.update({"left_hand":Pose((1,0,0)),"right_hand":Pose((2,0,0))},200)
        reference=p.stop();p.discard()
        p.select_channels(("bone:right_hand",))
        p.update({"right_hand":Pose((4,0,0))},250)
        p.arm();p.start(300);p.update({"right_hand":Pose((5,0,0))},350)
        replacement=p.stop()
        merged=p.review_pass(reference,replacement,("bone:right_hand",))
        left=[k.pose.position for k in merged.keys if k.channel_id=="bone:left_hand"]
        right=[k.pose.position for k in merged.keys if k.channel_id=="bone:right_hand"]
        self.assertTrue(left);self.assertTrue(right)
        self.assertTrue(all(pos[0]==1 for pos in left))
        self.assertTrue(all(pos[0]==5 for pos in right))
    def test_missing_selected_controller_suspends_pass(self):
        p=puppet();p.select_channels(("bone:left_hand",))
        p.update({"left_hand":Pose()},100);p.arm();p.start(150)
        with self.assertRaises(ValueError):p.update({"right_hand":Pose()},200)
        self.assertTrue(p.suspended)
        self.assertTrue(p.review.gaps)
    def test_mapping_changes_end_capture(self):
        p=puppet();p.update({"left_hand":Pose(),"right_hand":Pose()},100)
        with self.assertRaises(ValueError):
            p.update({"left_hand":Pose()},200,mapping_identity=MappingIdentity("new","o","r","p"))
        self.assertTrue(p.suspended)
    def test_channel_selection_cannot_change_armed_pass(self):
        p=puppet();p.update({"left_hand":Pose(),"right_hand":Pose()},100);p.arm()
        with self.assertRaises(ValueError):p.select_channels(("bone:left_hand",))
    def test_object_mapping_outputs_world_pose_not_rest_delta(self):
        mid=MappingIdentity("s","o","object","p")
        m=TargetMapping.capture(mid,"left_hand","puppet",Pose(),Pose((3,0,0)),Pose(),rest_local=Pose((3,0,0)))
        p=PuppetSession((m,),CaptureIdentity("r",1,0,"runtime","cal","o"))
        basis=p.update({"left_hand":Pose((1,0,0))},100)
        self.assertEqual(basis[0][1].position,(4,0,0))


    def test_reference_preview_replays_unselected_channel_only_on_copy(self):
        p=puppet()
        p.update({"left_hand":Pose(),"right_hand":Pose()},100)
        p.arm();p.start(150);p.update({"left_hand":Pose((1,0,0)),"right_hand":Pose((2,0,0))},200)
        reference=p.stop();p.set_reference(reference);p.discard()
        p.select_channels(("bone:right_hand",))
        p.update({"right_hand":Pose((3,0,0))},250);p.arm();p.start(300)
        basis=dict(p.update({"right_hand":Pose((5,0,0))},350))
        self.assertEqual(basis["left_hand"].position,(1,0,0))
        self.assertEqual(basis["right_hand"].position,(5,0,0))
        replacement=p.stop()
        self.assertEqual(len(replacement.channels),2)
        self.assertEqual({o.channel_id for o in replacement.observations},{"bone:right_hand"})


    def test_reference_preview_does_not_interpolate_across_capture_gap(self):
        p=puppet()
        p.update({"left_hand":Pose(),"right_hand":Pose()},0)
        p.arm();p.start(0)
        p.update({"left_hand":Pose((1,0,0)),"right_hand":Pose()},1)
        p.update({"left_hand":Pose((2,0,0)),"right_hand":Pose()},125000000)
        reference=p.stop()
        reference=replace(reference,gaps=(Gap(40000000,90000000,"explicit-test-gap",("bone:left_hand",)),))
        p.set_reference(reference);p.discard()
        p.select_channels(("bone:right_hand",));p.resume_reference(1000000000)
        self.assertEqual(p.reference_preview(1060000000),())
