import json
import unittest
from bvr_workspatial.mocap.bindings import Binding, BindingProfile, REQUIRED_ROLES
from bvr_workspatial.mocap.device_registry import DeviceRegistry, DeviceObservation, Validity


def profile(unknown=False):
    return BindingProfile("six-point", tuple(Binding(role, None if unknown else "physical:"+role, "runtime:"+role, True)
                                            for role in REQUIRED_ROLES))


def observations(session=1, validity=Validity.VALID, unknown=False):
    return tuple(DeviceObservation("handle:"+role, "runtime:"+role, session,
                  None if unknown else "physical:"+role, validity, True, frozenset({"pose"}), 10.0, None)
                 for role in REQUIRED_ROLES)


class DeviceRegistryTests(unittest.TestCase):
    def test_shuffle_preserves_identity_and_revision(self):
        registry = DeviceRegistry(profile())
        registry.update(observations(), 1)
        identity = registry.binding_identity
        registry.update(tuple(reversed(observations())), 1)
        self.assertEqual(identity, registry.binding_identity)
        self.assertEqual(registry.roles["left_foot"].observation.physical_id, "physical:left_foot")
        self.assertTrue(registry.can_arm())

    def test_profile_roundtrip_has_no_transient_handles(self):
        data = profile().to_json()
        self.assertNotIn("handle:", data)
        self.assertNotIn("session", data)
        self.assertEqual(profile().fingerprint, BindingProfile.from_json(data).fingerprint)

    def test_reject_unknown_json_schema_and_fields(self):
        data = json.loads(profile().to_json())
        data["version"] = 2
        with self.assertRaises(ValueError): BindingProfile.from_json(json.dumps(data))
        data["version"] = 1
        data["bindings"][0]["enumeration_index"] = 0
        with self.assertRaises(ValueError): BindingProfile.from_json(json.dumps(data))

    def test_unknown_identity_confirmation_does_not_persist(self):
        registry = DeviceRegistry(profile(unknown=True))
        registry.update(observations(unknown=True), 1)
        self.assertFalse(registry.can_arm())
        for role in REQUIRED_ROLES: registry.confirm_unknown(role, "handle:"+role, 1)
        self.assertTrue(registry.can_arm())
        restored = DeviceRegistry(BindingProfile.from_json(registry.profile.to_json()))
        restored.update(observations(unknown=True), 1)
        self.assertFalse(restored.can_arm())

    def test_unknown_identity_restart_requires_confirmation(self):
        registry = DeviceRegistry(profile(unknown=True))
        registry.update(observations(unknown=True), 1)
        for role in REQUIRED_ROLES: registry.confirm_unknown(role, "handle:"+role, 1)
        previous = registry.binding_identity
        registry.update(observations(session=2, unknown=True), 2)
        self.assertFalse(registry.can_arm())
        self.assertNotEqual(previous, registry.binding_identity)
        with self.assertRaises(ValueError): registry.confirm_unknown("head","handle:head",1)

    def test_stable_identity_reconnect_cannot_swap_feet(self):
        registry = DeviceRegistry(profile())
        registry.update(observations(), 1)
        obs = list(observations())
        left, right = obs[4], obs[5]
        obs[4] = DeviceObservation(left.observation_key, left.runtime_role,1,right.physical_id,Validity.VALID,True)
        obs[5] = DeviceObservation(right.observation_key,right.runtime_role,1,left.physical_id,Validity.VALID,True)
        registry.update(obs,1)
        self.assertFalse(registry.can_arm())
        self.assertIsNone(registry.roles["left_foot"].observation)

    def test_duplicate_physical_id_rejected(self):
        obs = list(observations())
        obs[1] = DeviceObservation("unique-handle",obs[1].runtime_role,1,obs[0].physical_id,Validity.VALID,True)
        registry = DeviceRegistry(profile())
        registry.update(observations(),1)
        with self.assertRaises(ValueError): registry.update(obs,1)
        self.assertFalse(registry.can_arm())

    def test_stale_and_mixed_session_rejected(self):
        registry = DeviceRegistry(profile())
        registry.update(observations(session=2),2)
        with self.assertRaises(ValueError): registry.update(observations(),1)
        with self.assertRaises(ValueError): registry.update(observations(),2)


    def test_unknown_disconnect_same_session_requires_reconfirmation(self):
        r=DeviceRegistry(profile(unknown=True))
        r.update(observations(unknown=True),1)
        for role in REQUIRED_ROLES: r.confirm_unknown(role,"handle:"+role,1)
        r.update(observations(unknown=True)[:-1],1)
        r.update(observations(unknown=True),1)
        self.assertFalse(r.can_arm())
        r.confirm_unknown("right_foot","handle:right_foot",1)
        self.assertTrue(r.can_arm())

    def test_changed_stable_runtime_handle_keeps_physical_identity(self):
        r=DeviceRegistry(profile())
        r.update(observations(),1)
        old=r.binding_identity
        changed=tuple(DeviceObservation("new:"+o.observation_key,o.runtime_role,1,o.physical_id,
                                       Validity.VALID,True) for o in observations())
        r.update(changed,1)
        self.assertEqual(old,r.binding_identity)
        self.assertTrue(r.can_arm())

    def test_snapshot_role_collision_is_rejected_fail_closed(self):
        r=DeviceRegistry(profile())
        r.update(observations(),1)
        obs=list(observations())
        obs[1]=DeviceObservation("new-handle",obs[0].runtime_role,1,obs[1].physical_id,Validity.VALID,True)
        with self.assertRaises(ValueError): r.update(obs,1)
        self.assertFalse(r.can_arm())

    def test_unconfirmed_stable_assignment_cannot_arm(self):
        p=BindingProfile("p",tuple(Binding(role,"physical:"+role,"runtime:"+role,False) for role in REQUIRED_ROLES))
        r=DeviceRegistry(p)
        r.update(observations(),1)
        self.assertFalse(r.can_arm())


    def test_unknown_reported_loss_requires_reconfirmation_same_handle(self):
        r=DeviceRegistry(profile(unknown=True))
        r.update(observations(unknown=True),1)
        for role in REQUIRED_ROLES: r.confirm_unknown(role,"handle:"+role,1)
        old=r.binding_identity
        r.update(observations(unknown=True,validity=Validity.LOST),1)
        self.assertNotEqual(old,r.binding_identity)
        r.update(observations(unknown=True),1)
        self.assertFalse(r.can_arm())

    def test_unknown_binding_needs_reconfirmation_if_transient_handle_changes(self):
        r=DeviceRegistry(profile(unknown=True))
        r.update(observations(unknown=True),1)
        for role in REQUIRED_ROLES: r.confirm_unknown(role,"handle:"+role,1)
        old=r.binding_identity
        changed=tuple(DeviceObservation("new:"+o.observation_key,o.runtime_role,1,None,Validity.VALID,True)
                      for o in observations(unknown=True))
        r.update(changed,1)
        self.assertNotEqual(old,r.binding_identity)
        self.assertFalse(r.can_arm())


    def test_mutable_observation_ducks_cannot_gain_authority(self):
        from types import SimpleNamespace
        ducks=tuple(SimpleNamespace(**{**o.__dict__,"validity":"LOST"}) for o in observations())
        r=DeviceRegistry(profile())
        r.update(observations(),1)
        with self.assertRaises(ValueError): r.update(ducks,1)
        self.assertFalse(r.can_arm())

    def test_registry_requires_binding_profile_instance(self):
        from types import SimpleNamespace
        fake=SimpleNamespace(bindings=profile().bindings,fingerprint="fake")
        with self.assertRaises(ValueError): DeviceRegistry(fake)
        r=DeviceRegistry(profile())
        with self.assertRaises(ValueError): r.set_profile(fake)

    def test_snapshot_consumption_is_bounded(self):
        from bvr_workspatial.mocap import device_registry
        limit=getattr(device_registry,"MAX_OBSERVATIONS",64)
        pulled=[]
        def endless():
            for _ in range(1000):
                pulled.append(1)
                yield observations()[0]
        r=DeviceRegistry(profile())
        with self.assertRaises(ValueError): r.update(endless(),1)
        self.assertLessEqual(len(pulled),limit+1)

    def test_profile_rejects_mutable_binding_duck(self):
        from types import SimpleNamespace
        row=SimpleNamespace(semantic_role="head",physical_id="head",runtime_role="head",user_confirmed=True)
        with self.assertRaises(ValueError): BindingProfile("duck",(row,))


    def test_profile_has_explicit_six_row_capacity(self):
        pulled=[]
        def rows():
            for _ in range(1000):
                pulled.append(1)
                yield Binding("head","head","head",True)
        with self.assertRaises(ValueError): BindingProfile("overflow",rows())
        self.assertEqual(len(pulled),7)

    def test_profile_detaches_mutable_outer_sequence(self):
        rows=list(profile().bindings)
        p=BindingProfile("immutable",rows)
        old=p.fingerprint
        rows[0]=Binding("head","different","runtime:head",True)
        self.assertEqual(old,p.fingerprint)
