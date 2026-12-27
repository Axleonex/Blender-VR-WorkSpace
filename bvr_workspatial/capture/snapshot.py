"""Complete same-session pose snapshots for review; no rig or scene mutation."""
from dataclasses import dataclass
from fractions import Fraction
from uuid import UUID, uuid4

from .schema import CaptureIdentity, FrameRate, Observation, Take, Validity, _bounded_tuple


@dataclass(frozen=True)
class SnapshotObservation:
    observation: Observation
    identity: CaptureIdentity

    def __post_init__(self):
        if not isinstance(self.observation, Observation) or not isinstance(self.identity, CaptureIdentity):
            raise ValueError("typed observation and identity required")


def snapshot_take(channels, observations, identity, *, frame_rate=None,
                  starting_frame=1, wall_clock_description="", max_channels=256,
                  max_payload_bytes=8 * 1024 * 1024):
    """Freeze one host update; hardware simultaneity remains unverified."""
    if not isinstance(identity, CaptureIdentity):
        raise ValueError("typed capture identity required")
    channels = _bounded_tuple(channels, max_channels, "snapshot channels")
    observations = _bounded_tuple(observations, max_channels, "snapshot observations")
    if not channels:
        raise ValueError("snapshot requires admitted channels")
    if (isinstance(max_payload_bytes, bool) or not isinstance(max_payload_bytes, int)
        or max_payload_bytes < 1):
        raise ValueError("positive snapshot payload cap required")
    if not observations or any(not isinstance(o, SnapshotObservation) for o in observations):
        raise ValueError("snapshot requires typed complete observation set")
    if any(o.identity != identity for o in observations):
        raise ValueError("mixed or stale snapshot identity")
    rows = tuple(o.observation for o in observations)
    expected = {c.channel_id for c in channels}
    observed = [o.channel_id for o in rows]
    if len(set(observed)) != len(observed) or set(observed) != expected:
        raise ValueError("snapshot requires exactly one observation per admitted channel")
    if len({o.observation_time_ns for o in rows}) != 1:
        raise ValueError("snapshot must come from one host update")
    if any(o.validity == Validity.INVALID for o in rows):
        raise ValueError("invalid observation cannot form a reviewed complete pose")
    reviewed = Take(
        str(uuid4()), identity, channels, rows[0].observation_time_ns,
        frame_rate or FrameRate(), Fraction(starting_frame),
        tuple(sorted(rows, key=lambda o: o.channel_id)),
        filters=(("capture_kind", "pose_snapshot"),
                 ("temporal_alignment", "one-host-update;hardware-simultaneity-unverified")),
        wall_clock_description=wall_clock_description,
        stop_reason="pose-snapshot-review",
    )
    if len(reviewed.to_json().encode("utf-8")) > max_payload_bytes:
        raise ValueError("snapshot payload capacity exceeded")
    return reviewed


class PoseSnapshotter:
    """Bounded command deduplication; repeated dispatch returns the same take.

    Snapshot tokens are distinct from input command tokens. Resetting a session
    requires a fresh instance; a completed-command capacity never wraps.
    """
    def __init__(self, max_commands=64):
        if isinstance(max_commands, bool) or not isinstance(max_commands, int) or max_commands < 1:
            raise ValueError("positive command cap required")
        self._max_commands = max_commands
        self._commands = {}
        self._identity = None
        self._expired = False

    def snapshot(self, command_token, channels, observations, identity, **kwargs):
        UUID(command_token)
        if not isinstance(identity, CaptureIdentity):
            raise ValueError("typed capture identity required")
        if self._expired:
            raise ValueError("snapshot session expired; create a fresh instance")
        if self._identity is not None and identity != self._identity:
            self._expired = True
            raise ValueError("snapshot identity changed; create a fresh instance")
        maximum = kwargs.get("max_channels", 256)
        channels = _bounded_tuple(channels, maximum, "snapshot channels")
        observations = _bounded_tuple(observations, maximum, "snapshot observations")
        if command_token in self._commands:
            old_identity, old_channels, previous = self._commands[command_token]
            if identity != old_identity or channels != old_channels:
                raise ValueError("stale snapshot command identity")
            if any(not isinstance(o, SnapshotObservation) or o.identity != identity
                   for o in observations):
                raise ValueError("mixed or stale duplicate dispatch")
            return previous
        if len(self._commands) >= self._max_commands:
            raise ValueError("snapshot command capacity reached; explicit new session required")
        reviewed = snapshot_take(channels, observations, identity, **kwargs)
        self._identity = identity
        self._commands[command_token] = (identity, channels, reviewed)
        return reviewed
