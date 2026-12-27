import unittest
from bvr_workspatial.puppetry.rig_adapter import reference_contract,RigContract,BoneSpec
from bvr_workspatial.puppetry.retarget import retarget_armature_poses


class RetargetTests(unittest.TestCase):
    def test_matching_explicit_profile_preserves_rest_pose(self):
        source=reference_contract("source");target=reference_contract("target")
        result=retarget_armature_poses(source,target,tuple((b.name,b.rest_pose) for b in source.bones))
        for (name,actual),bone in zip(result,target.bones):
            self.assertEqual(name,bone.name)
            for a,b in zip(actual.position,bone.rest_pose.position):self.assertAlmostEqual(a,b,places=9)
            self.assertAlmostEqual(abs(sum(a*b for a,b in zip(actual.rotation,bone.rest_pose.rotation))),1,places=9)
    def test_changed_proportions_are_rejected(self):
        source=reference_contract("source");bones=list(source.bones)
        b=bones[-1];bones[-1]=BoneSpec(b.name,b.parent,b.head,(b.tail[0],b.tail[1]+.1,b.tail[2]))
        target=RigContract("different",tuple(bones),source.role_bones)
        with self.assertRaises(ValueError):
            retarget_armature_poses(source,target,tuple((b.name,b.rest_pose) for b in source.bones))
