import unittest
from dataclasses import replace,FrozenInstanceError
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.interaction import Interaction,CompletionRequest,CaptureToken
from bvr_workspatial.scene_gateway import *

class SceneGatewayTests(unittest.TestCase):
    def setup_gateway(self,binding=Binding.SOFTWARE_TEST):
        self.source=SourceDescriptor("stable-uuid","r0",Pose())
        target=PreparedTarget(self.source,(-1,-1,-1,1,1,1),("Place","FreeGrab"))
        manifest=PreparedManifest((target,),1)
        self.calls=[]
        def apply(uid,pose):
            self.calls.append(("apply",uid,pose))
            self.source=replace(self.source,pose=pose,revision="r1")
            return True
        def restore(uid,pose):
            self.calls.append(("restore",uid,pose))
            self.source=replace(self.source,pose=pose,revision="restored")
            return True
        g=SceneGateway(manifest,lambda uid:self.source if uid==self.source.source_id else None,apply,restore,binding)
        g.sync_authority("session",0)
        return g

    def request(self,g,sequence=1):
        t=CaptureToken("session",0,sequence)
        self.assertTrue(g.authorize_capture(t))
        return CompletionRequest(t,"stable-uuid","r0","Place",Pose(),Pose((1,2,3)))

    def test_admission_and_manifest_freeze(self):
        s=SourceDescriptor("uid","r0",Pose())
        for change in [dict(identity_kind="object_name"),dict(editable=False),dict(linked=True),dict(constrained=True),dict(dependency_heavy=True),dict(kind="RIG"),dict(source_id=""),dict(revision="")]:
            with self.assertRaises(ValueError):PreparedTarget(replace(s,**change),(-1,-1,-1,1,1,1),("Place",))
        t=PreparedTarget(s,[-1,-1,-1,1,1,1],["Place"])
        m=PreparedManifest([t],1)
        self.assertIsInstance(m.targets,tuple);self.assertIsInstance(t.proxy_bounds,tuple)
        with self.assertRaises(FrozenInstanceError):m.targets=()
        with self.assertRaises(ValueError):PreparedManifest((t,t),1)
        with self.assertRaises(ValueError):PreparedManifest((t,t),2)
        with self.assertRaises(ValueError):PreparedTarget(s,(-1,-1,-1,1,1,1),("Aim",))

    def test_apply_duplicate_cancel_and_consumed_token(self):
        g=self.setup_gateway();r=self.request(g)
        result=g.commit(r)
        self.assertTrue(result.applied);self.assertEqual(result.status,"SOFTWARE_APPLIED")
        self.assertEqual(self.source.pose,r.preview_pose)
        self.assertFalse(g.commit(r).applied);self.assertEqual(len(self.calls),1)
        self.assertFalse(g.authorize_capture(r.token))
        # Cancellation has no callback.
        g=self.setup_gateway();r=self.request(g);g.revoke_capture(r.token)
        self.assertEqual(g.commit(r).status,"REJECTED");self.assertEqual(self.calls,[])

    def test_native_default_unqualified(self):
        g=self.setup_gateway(Binding.UNQUALIFIED);r=self.request(g)
        self.assertEqual(g.commit(r).status,"UNQUALIFIED");self.assertEqual(self.calls,[])

    def test_stale_and_deleted_before_any_write(self):
        for change in [dict(revision="new"),dict(pose=Pose((9,0,0))),dict(source_id="replaced"),dict(editable=False),dict(linked=True),dict(constrained=True),dict(dependency_heavy=True)]:
            g=self.setup_gateway();r=self.request(g)
            self.source=replace(self.source,**change)
            self.assertEqual(g.commit(r).status,"REJECTED");self.assertEqual(self.calls,[])
        g=self.setup_gateway();r=self.request(g);self.source=None
        g.resolve_source=lambda uid:None
        self.assertEqual(g.commit(r).status,"REJECTED");self.assertEqual(self.calls,[])

    def test_operation_preserves_required_components(self):
        g=self.setup_gateway();r=self.request(g)
        invalid=replace(r,preview_pose=Pose((1,2,3),(0,1,0,0)))
        self.assertEqual(g.commit(invalid).status,"REJECTED");self.assertEqual(self.calls,[])
        s=SourceDescriptor("camera","r0",Pose(),kind="CAMERA")
        target=PreparedTarget(s,(-1,-1,-1,1,1,1),("Aim",))
        g=SceneGateway(PreparedManifest((target,),1),lambda uid:s,binding=Binding.SOFTWARE_TEST)
        g.sync_authority("session",0);t=CaptureToken("session",0,1);g.authorize_capture(t)
        r=CompletionRequest(t,"camera","r0","Aim",Pose(),Pose((1,0,0)))
        self.assertEqual(g.commit(r).status,"REJECTED")

    def test_generation_invalidates_and_reordering(self):
        g=self.setup_gateway();r=self.request(g)
        g.sync_authority("session",1)
        self.assertEqual(g.commit(r).status,"REJECTED");self.assertEqual(self.calls,[])
        with self.assertRaises(ValueError):g.sync_authority("session",0)
        self.assertFalse(g.authorize_capture(r.token))
        t=CaptureToken("session",1,2);self.assertTrue(g.authorize_capture(t))
        self.assertFalse(g.authorize_capture(CaptureToken("session",1,1)))

    def test_write_failure_restore_and_duplicate(self):
        g=self.setup_gateway();r=self.request(g)
        original=g.apply_pose
        def partial(uid,pose):
            original(uid,pose)
            raise RuntimeError("partial injected failure")
        g.apply_pose=partial
        result=g.commit(r)
        self.assertEqual(result.status,"ROLLED_BACK")
        self.assertEqual(self.source.pose,Pose())
        self.assertEqual([c[0] for c in self.calls],["apply","restore"])
        self.assertEqual(g.commit(r).status,"REJECTED")
        self.assertEqual(len(self.calls),2)

    def test_unconfirmed_restoration_faults_closed(self):
        g=self.setup_gateway();r=self.request(g)
        g.apply_pose=lambda uid,pose:False
        g.restore_pose=lambda uid,pose:False
        self.assertEqual(g.commit(r).status,"FAULTED")
        self.assertFalse(g.authorize_capture(CaptureToken("session",0,2)))
        self.assertEqual(g.commit(r).status,"FAULTED")

    def test_transaction_postverification_and_reentrancy(self):
        g=self.setup_gateway();r=self.request(g)
        # An injected callback that claims success without a mutation fails verification.
        g.apply_pose=lambda uid,pose:True
        self.assertEqual(g.commit(r).status,"ROLLED_BACK")
        g=self.setup_gateway();r=self.request(g)
        original=g.apply_pose
        def reentrant(uid,pose):
            self.assertEqual(g.commit(r).status,"REJECTED")
            self.assertFalse(g.authorize_capture(CaptureToken("session",0,2)))
            return original(uid,pose)
        g.apply_pose=reentrant
        self.assertTrue(g.commit(r).applied);self.assertEqual(len(self.calls),1)

if __name__=="__main__":unittest.main()
