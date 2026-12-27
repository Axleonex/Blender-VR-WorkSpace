import unittest
from dataclasses import FrozenInstanceError
from bvr_workspatial.interaction import *
from bvr_workspatial.coordinates import Pose

class InteractionTests(unittest.TestCase):
    def capture(self,i):
        i.released(i.snapshot.generation)
        return i.activate("stable-id","revision-1","Place",Pose(),i.snapshot.generation)

    def test_consumption_at_most_once(self):
        i=Interaction("test");token=self.capture(i)
        old=i.snapshot
        i.preview(token,Pose((3,2,1)))
        r=i.complete(token)
        self.assertEqual(r.preview_pose.position,(3,2,1))
        self.assertIsNone(i.complete(token));self.assertIsNone(i.snapshot.capture)
        self.assertEqual(old.capture.preview_pose.position,(0,0,0))
        with self.assertRaises(FrozenInstanceError):r.operation="Aim"

    def test_cancel_release_and_reordered_events(self):
        for order in [("cancel","complete"),("complete","cancel"),("cancel","cancel","complete"),("complete","complete")]:
            i=Interaction("test");t=self.capture(i);requests=[]
            for event in order:
                result=getattr(i,event)(t)
                if isinstance(result,CompletionRequest):requests.append(result)
            self.assertLessEqual(len(requests),1)
            if order[0]=="cancel":self.assertEqual(requests,[])

    def test_generations_reject_stale_events(self):
        i=Interaction("test");t=self.capture(i);old=i.snapshot.generation
        i.invalidate("origin changed");i.resume_session()
        self.assertIsNone(i.complete(t));self.assertFalse(i.preview(t,Pose()))
        self.assertFalse(i.released(old))
        self.assertIsNone(i.activate("id","rev","Place",Pose(),i.snapshot.generation))
        i.released(i.snapshot.generation)
        new=i.activate("id","rev","Place",Pose(),i.snapshot.generation)
        self.assertNotEqual(new,t);self.assertIsNone(i.complete(t))
        self.assertIsNotNone(i.complete(new))

    def test_held_and_simultaneous_commands(self):
        i=Interaction()
        self.assertIsNone(i.activate("id","rev","Place",Pose(),0))
        t=self.capture(i)
        self.assertIsNone(i.activate("id","rev","Aim",Pose(),0))
        self.assertFalse(i.released(0))
        self.assertTrue(i.cancel(t))
        self.assertIsNone(i.activate("id","rev","Place",Pose(),0))
        i.released(0);new=i.activate("id","rev","Place",Pose(),0)
        self.assertNotEqual(t,new)

    def test_mutable_identity_rejected(self):
        with self.assertRaises(ValueError):Interaction(["mutable"])
        i=Interaction();i.released(0)
        for source,revision in [(["id"],"rev"),("id",["rev"])]:
            with self.assertRaises(ValueError):i.activate(source,revision,"Place",Pose(),0)
        with self.assertRaises(ValueError):i.hover(["id"],0)
        with self.assertRaises(ValueError):i.invalidate(["reason"])

    def test_hover_and_suspend(self):
        i=Interaction()
        i.hover("id",0);self.assertEqual(i.snapshot.state,State.HOVER)
        i.invalidate("focus")
        self.assertFalse(i.hover("id",1))
        self.assertIsNone(i.activate("id","rev","Place",Pose(),1))
        i.resume_session();self.assertEqual(i.snapshot.state,State.IDLE)

if __name__=="__main__":unittest.main()
