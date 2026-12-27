"""Explicit source-preserving basis mapping and selected reference-pass review."""
from ..coordinates import Pose,compose,inverse
from ..capture.passes import merge_reference_pass,PassCompatibility
from .rig_adapter import RigContract


def retarget_armature_poses(source_contract,target_contract,source_poses):
    """Matching explicit profile/rest dimensions only; arbitrary rigs are rejected."""
    if type(source_contract) is not RigContract or type(target_contract) is not RigContract:
        raise ValueError("Admitted rig contracts required")
    if source_contract.profile!=target_contract.profile:
        raise ValueError("Unsupported retarget profile")
    source=source_contract.by_name;target=target_contract.by_name
    if set(source)!=set(target):raise ValueError("Bone maps differ")
    poses=dict(source_poses)
    if set(poses)!=set(source) or any(type(p) is not Pose for p in poses.values()):
        raise ValueError("Complete typed source poses required")
    result=[]
    for bone in target_contract.bones:
        original=source[bone.name]
        if original.parent!=bone.parent or abs(original.length-bone.length)>1e-6:
            raise ValueError("Proportion/topology retargeting is unsupported")
        correction=compose(bone.rest_pose,inverse(original.rest_pose))
        result.append((bone.name,compose(correction,poses[bone.name])))
    return tuple(result)


def review_selected_pass(reference,replacement,selected_channels,contract,**kwargs):
    compatibility=PassCompatibility(contract.rig_id,contract.fingerprint,kwargs.pop("mapping_id"),kwargs.pop("solver_profile_id"))
    return merge_reference_pass(reference,replacement,selected_channels,
        reference_compatibility=compatibility,replacement_compatibility=compatibility,**kwargs)
