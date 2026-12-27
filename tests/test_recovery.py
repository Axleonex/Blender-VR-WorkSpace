import unittest
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.interaction import Interaction
from bvr_workspatial.recovery import ParkedSlot
from bvr_workspatial.tools.stage import free_grab

class RecoveryTests(unittest.TestCase):
    def parked(self):
        i=Interaction("session");i.released(0)
        t=i.activate("id","rev","FreeGrab",Pose(),0)
        i.preview(t,Pose((3,0,0)))
        slot=ParkedSlot();slot.park("draft",i.snapshot.capture,"origin","profile")
        i.invalidate("interruption")
        return i,t,slot

    def test_mutable_metadata_rejected(self):
        i=Interaction("session");i.released(0);i.activate("id","rev","Place",Pose(),0)
        slot=ParkedSlot()
        with self.assertRaises(ValueError):slot.park(["name"],i.snapshot.capture,"origin","profile")

    def test_slot_explicit_replacement_and_discard(self):
        i,t,slot=self.parked()
        i.resume_session();i.released(1)
        new=i.activate("id","rev","FreeGrab",Pose(),1)
        with self.assertRaises(ValueError):slot.park("replace",i.snapshot.capture,"origin","profile")
        self.assertTrue(slot.discard());self.assertFalse(slot.discard())
        slot.park("replacement",i.snapshot.capture,"origin","profile")
        slot.file_loaded();self.assertIsNone(slot.preview)

    def test_resume_revalidates_source_origin_profile(self):
        i,t,slot=self.parked()
        for identity,rev,origin,profile,admitted in [
            ("deleted","rev","origin","profile",True),
            ("id","changed","origin","profile",True),
            ("id","rev","changed","profile",True),
            ("id","rev","origin","changed",True),
            ("id","rev","origin","profile",False)]:
            with self.assertRaises(ValueError):
                slot.prepare_resume(identity,rev,origin,profile,Pose(),admitted)
        self.assertIsNotNone(slot.preview)

    def test_resume_fresh_hand_offset_and_intent(self):
        i,t,slot=self.parked()
        ref=slot.prepare_resume("id","rev","origin","profile",Pose((9,0,0)))
        self.assertEqual(free_grab(ref.grab_reference,Pose((9,0,0))).position,(3,0,0))
        i.resume_session()
        self.assertIsNone(i.activate("id","rev","FreeGrab",Pose(),1))
        self.assertIsNone(i.complete(t))
        i.released(1)
        fresh=i.activate("id","rev","FreeGrab",ref.draft.preview_pose,1)
        self.assertNotEqual(t,fresh)

if __name__=="__main__":unittest.main()
