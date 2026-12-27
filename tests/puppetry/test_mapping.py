import math
import unittest
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.puppetry.mapping import MappingIdentity,TargetMapping


IDENTITY=MappingIdentity("session","origin","rig","profile")


class MappingTests(unittest.TestCase):
    def test_neutral_offset_world_parent_local(self):
        m=TargetMapping.capture(IDENTITY,"left_hand","control:left",
            Pose((1,0,0)),Pose((3,0,0)),Pose((2,0,0)))
        self.assertEqual(m.target_local(Pose((2,0,0)),identity=IDENTITY).position,(2.0,0.0,0.0))

    def test_parent_uniform_scale_and_rest_delta(self):
        m=TargetMapping.capture(IDENTITY,"head","control:head",
            Pose(),Pose((0,0,4)),Pose(),(2,2,2),Pose((0,0,1)))
        self.assertEqual(m.target_local(Pose((0,0,2)),identity=IDENTITY).position,(0,0,3))
        self.assertEqual(m.rest_delta(Pose((0,0,2)),identity=IDENTITY).position,(0,0,2))

    def test_orientation_neutral_is_preserved(self):
        s=math.sqrt(0.5)
        m=TargetMapping.capture(IDENTITY,"head","control:head",
                               Pose(),Pose((0,0,0),(s,0,0,s)),Pose())
        target=m.target_local(Pose(),identity=IDENTITY)
        self.assertAlmostEqual(abs(sum(a*b for a,b in zip(target.rotation,(s,0,0,s)))),1)

    def test_changed_identity_or_unobserved_target_rejected(self):
        m=TargetMapping.capture(IDENTITY,"left_hand","c",Pose(),Pose(),Pose())
        with self.assertRaises(ValueError):
            m.target_local(Pose(),identity=MappingIdentity("new","origin","rig","profile"))
        with self.assertRaises(ValueError):
            m.target_local(Pose(),identity=IDENTITY,observed=False)

    def test_nonuniform_or_mirrored_parent_scale_rejected(self):
        for scale in ((1,2,1),(-1,1,1)):
            with self.assertRaises(ValueError):
                TargetMapping.capture(IDENTITY,"head","c",Pose(),Pose(),Pose(),scale)


    def test_mapping_rejects_mutable_identity_ids_and_pose_ducks(self):
        values=dict(identity=IDENTITY,observed_role="head",control_identity="control:head",
                    neutral_offset=Pose(),parent_to_world=Pose(),rest_local=Pose())
        for field,bad in (("identity",["session","origin","rig","profile"]),
                          ("observed_role",["head"]),("control_identity",["control:head"]),
                          ("neutral_offset",[0,0,0]),("parent_to_world",[0,0,0]),
                          ("rest_local",[0,0,0])):
            kwargs=dict(values);kwargs[field]=bad
            with self.subTest(field=field):
                with self.assertRaises(ValueError): TargetMapping(**kwargs)
