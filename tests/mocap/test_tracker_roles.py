import unittest
from bvr_workspatial.mocap.bindings import Binding, BindingProfile, REQUIRED_ROLES
from bvr_workspatial.mocap.device_registry import DeviceRegistry, DeviceObservation, Validity, RoleStatus


class TrackerRoleTests(unittest.TestCase):
    def test_missing_roles_cannot_arm(self):
        profile = BindingProfile("head-only",(Binding("head","head","head",True),))
        registry = DeviceRegistry(profile)
        registry.update((DeviceObservation("head","head",1,"head",Validity.VALID,True),),1)
        self.assertFalse(registry.can_arm())

    def test_duplicate_semantic_runtime_physical_roles_rejected(self):
        with self.assertRaises(ValueError):
            BindingProfile("duplicate",(Binding("head","a","a"),Binding("head","b","b")))
        with self.assertRaises(ValueError):
            BindingProfile("duplicate",(Binding("head","a","same"),Binding("waist","b","same")))
        with self.assertRaises(ValueError):
            BindingProfile("duplicate",(Binding("head","same","a"),Binding("waist","same","b")))

    def test_unknown_validity_not_valid_or_lost(self):
        bindings = tuple(Binding(role,role,role,True) for role in REQUIRED_ROLES)
        registry = DeviceRegistry(BindingProfile("p",bindings))
        registry.update(tuple(DeviceObservation(role,role,1,role,Validity.UNKNOWN,True) for role in REQUIRED_ROLES),1)
        self.assertTrue(all(role.status is RoleStatus.UNKNOWN for role in registry.roles.values()))
        self.assertFalse(registry.can_arm())
        self.assertTrue(registry.can_arm(allow_manual_unknown=True))
        self.assertIn("manual-stop",registry.validity_limit)

    def test_missing_pose_is_unknown_and_cannot_arm_even_manual(self):
        profile=BindingProfile("p",tuple(Binding(role,role,role,True) for role in REQUIRED_ROLES))
        registry=DeviceRegistry(profile)
        registry.update(tuple(DeviceObservation(role,role,1,role,Validity.UNKNOWN,False) for role in REQUIRED_ROLES),1)
        self.assertFalse(registry.can_arm(allow_manual_unknown=True))

    def test_unknown_physical_identity_requires_confirmation_even_when_valid(self):
        profile=BindingProfile("p",tuple(Binding(role,None,role,True) for role in REQUIRED_ROLES))
        registry=DeviceRegistry(profile)
        registry.update(tuple(DeviceObservation(role,role,1,None,Validity.VALID,True) for role in REQUIRED_ROLES),1)
        self.assertFalse(registry.can_arm())
