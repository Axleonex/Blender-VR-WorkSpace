import unittest
from bvr_workspatial.coordinates import Pose
from bvr_workspatial.puppetry.rig_adapter import BoneSpec,RigContract,reference_contract


class RigAdmissionTests(unittest.TestCase):
    def test_supported_fixture_has_explicit_sixpoint_roles(self):
        contract=reference_contract("rig-id")
        self.assertEqual(len(contract.bones),16)
        self.assertEqual(dict(contract.role_bones)["waist"],"root")
    def test_cycle_or_unsupported_profile_is_rejected(self):
        with self.assertRaises(ValueError):RigContract("r",(BoneSpec("a","a",(0,0,0),(0,0,1)),),())
        with self.assertRaises(ValueError):RigContract("r",reference_contract().bones,(),"arbitrary-rig")
    def test_basis_of_rest_pose_is_identity_for_every_bone(self):
        c=reference_contract()
        basis=c.basis_poses(tuple((b.name,b.rest_pose) for b in c.bones))
        for name,pose in basis:
            for value in pose.position:self.assertAlmostEqual(value,0)
            self.assertAlmostEqual(abs(pose.rotation[0]),1)
    def test_complete_pose_set_required_for_basis_conversion(self):
        c=reference_contract()
        with self.assertRaises(ValueError):c.basis_poses((("root",Pose()),))


    def test_constructor_and_pose_inputs_are_bounded(self):
        c=reference_contract()
        with self.assertRaises(ValueError):RigContract("r",iter([c.bones[0]]*1000),c.role_bones)
        poses=tuple((b.name,b.rest_pose) for b in c.bones)
        with self.assertRaises(ValueError):c.basis_poses(iter(poses+(poses[0],)))
        with self.assertRaises(ValueError):c.armature_from_basis(iter([("root",Pose())]*1000))
