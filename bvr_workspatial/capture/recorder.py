"""Bounded temporary capture state; never calls Blender or mutates a scene."""
from dataclasses import dataclass
from enum import Enum
from fractions import Fraction
import json
from uuid import uuid4

from .schema import (
    CaptureIdentity, Channel, FrameRate, Gap, Observation, Take,
    _integer, _bounded_tuple, observation_payload_bytes,
)


class RecorderState(str, Enum):
    IDLE = "Idle"
    ARMED = "Armed"
    RECORDING = "Recording"
    REVIEW = "Review"
    APPLIED = "Applied"
    DISCARDED = "Discarded"


class StaleTakeToken(ValueError):
    pass


@dataclass(frozen=True)
class CaptureLimits:
    max_samples: int
    max_duration_ns: int
    max_payload_bytes: int
    max_channels: int = 64
    max_storage_bytes: int = 64 * 1024 * 1024

    def __post_init__(self):
        for name in ("max_samples", "max_duration_ns", "max_payload_bytes", "max_channels", "max_storage_bytes"):
            _integer(getattr(self, name), name, 1)
        if self.max_samples > self.max_payload_bytes:
            raise ValueError("sample slots exceed admitted byte budget")


class Recorder:
    """An independent token owns one take. Methods do not publish source data.

    mark_applied is a receipt acknowledgement AFTER the animation gateway has
    succeeded. It neither authorizes nor performs publication.
    """

    def __init__(self):
        self.state = RecorderState.IDLE
        self.token = None
        self.take = None
        self.stop_reason = ""
        self.publication_receipt = None
        self._count = 0
        self._payload_bytes = 0
        self._slots = []
        self._gaps = []
        self._last_times = {}
        self._last_global = None

    @property
    def sample_count(self):
        return self._count

    @property
    def remaining_samples(self):
        return 0 if not hasattr(self, "_limits") else self._limits.max_samples - self._count

    @property
    def payload_bytes(self):
        return self._payload_bytes

    def _check_token(self, token):
        if not token or token != self.token:
            raise StaleTakeToken("take token expired or belongs to another take")

    def _identity_current(self, identity):
        if identity != self._identity:
            self.interrupt(self.token, self._last_global or self._started,
                           "capture-identity-changed")
            return False
        return True

    def arm(self, channels, identity, limits, *, frame_rate=None, starting_frame=1,
            wall_clock_description="", filters=(), active_channel_ids=None):
        if self.state not in (RecorderState.IDLE, RecorderState.APPLIED, RecorderState.DISCARDED):
            raise ValueError("review, apply or discard the previous take before arming")
        if not isinstance(identity, CaptureIdentity) or not isinstance(limits, CaptureLimits):
            raise ValueError("typed identity and limits required")
        channels = _bounded_tuple(channels, limits.max_channels, "channels")
        if not 0 < len(channels) <= limits.max_channels:
            raise ValueError("channel count exceeds admission")
        declared_ids = {channel.channel_id for channel in channels}
        if active_channel_ids is None:
            active_ids = declared_ids
        else:
            admitted_ids = _bounded_tuple(active_channel_ids, limits.max_channels, "active channels")
            if not admitted_ids or len(set(admitted_ids)) != len(admitted_ids) or not set(admitted_ids) <= declared_ids:
                raise ValueError("active channels must be a distinct nonempty declared subset")
            active_ids = set(admitted_ids)
        filters = _bounded_tuple(filters, 64, "filter settings")
        token = str(uuid4())
        # Validate metadata before changing recorder state.
        template = Take(token, identity, channels, 0, frame_rate or FrameRate(),
                        Fraction(starting_frame), filters=filters,
                        wall_clock_description=wall_clock_description)
        metadata_bytes = len(template.to_json().encode("utf-8"))
        # Reserve worst-case bounded JSON for stop reason and one gap, including
        # escaped Unicode channel IDs; no cap is silently exceeded at stop.
        reserved_bytes = 32768 + len(json.dumps([c.channel_id for c in channels]).encode("utf-8"))
        metadata_bytes += reserved_bytes
        # A conservative admission estimate, not an RSS measurement. Both the
        # fixed slots and every bounded observation count against this budget.
        if limits.max_samples * 32768 + metadata_bytes > limits.max_storage_bytes:
            raise ValueError("conservative storage estimate exceeds memory budget")
        if metadata_bytes > limits.max_payload_bytes:
            raise ValueError("metadata exceeds payload budget")
        slots = [None] * limits.max_samples
        self.token = token
        self._identity = identity
        self._limits = limits
        self._channels = channels
        self._channel_ids = {c.channel_id for c in channels}
        self._active_channel_ids = active_ids
        self._frame_rate = template.frame_rate
        self._starting_frame = template.starting_frame
        self._wall_description = wall_clock_description
        self._filters = template.filters
        self._slots = slots
        self._count = 0
        self._payload_bytes = metadata_bytes
        self._gaps = []
        self._last_times = {}
        self._last_global = None
        self._started = None
        self.take = None
        self.stop_reason = ""
        self.publication_receipt = None
        self.state = RecorderState.ARMED
        return token

    def adopt_snapshot(self, take):
        """Adopt a validated single-pose review artifact without publishing it."""
        if not isinstance(take, Take):
            raise ValueError("typed snapshot Take required")
        if len(take.channels) > 256 or len(take.observations) > 256:
            raise ValueError("snapshot admission capacity exceeded")
        Take.from_dict(take.to_dict())
        if (("capture_kind", "pose_snapshot") not in take.filters or
            not take.observations or len(take.observations) != len(take.channels) or
            len({row.observation_time_ns for row in take.observations}) != 1 or
            {row.channel_id for row in take.observations} !=
                {channel.channel_id for channel in take.channels}):
            raise ValueError("complete single-pose snapshot required")
        payload_size = len(take.to_json().encode("utf-8"))
        if payload_size > 8 * 1024 * 1024:
            raise ValueError("snapshot payload admission exceeded")
        if self.state == RecorderState.REVIEW and self.token == take.take_id:
            if self.take != take:
                raise ValueError("conflicting snapshot token")
            return self.token
        if self.state not in (RecorderState.IDLE, RecorderState.APPLIED, RecorderState.DISCARDED):
            raise ValueError("finish or discard the prior review before adopting a snapshot")
        self.token = take.take_id
        self._identity = take.identity
        self._limits = CaptureLimits(len(take.observations), 1, 8 * 1024 * 1024, max_channels=256)
        self._channels = take.channels
        self._channel_ids = {channel.channel_id for channel in take.channels}
        self._active_channel_ids = {row.channel_id for row in take.observations}
        self._frame_rate = take.frame_rate
        self._starting_frame = take.starting_frame
        self._wall_description = take.wall_clock_description
        self._filters = take.filters
        self._slots = list(take.observations)
        self._count = len(take.observations)
        self._payload_bytes = payload_size
        self._gaps = list(take.gaps)
        self._last_times = {row.channel_id: row.observation_time_ns for row in take.observations}
        self._last_global = take.observations[-1].observation_time_ns
        self._started = take.started_at_ns
        self.take = take
        self.stop_reason = take.stop_reason
        self.publication_receipt = None
        self.state = RecorderState.REVIEW
        return self.token

    def start(self, token, observation_time_ns, identity):
        self._check_token(token)
        _integer(observation_time_ns, "start time")
        if self.state != RecorderState.ARMED:
            raise ValueError("start requires Armed state and explicit fresh intent")
        if identity != self._identity:
            raise ValueError("capture identity changed while armed; discard and rearm")
        self._started = observation_time_ns
        self._last_global = observation_time_ns
        self.state = RecorderState.RECORDING

    def append(self, token, observation, identity):
        self._check_token(token)
        if self.state != RecorderState.RECORDING:
            raise ValueError("append requires Recording")
        if not isinstance(observation, Observation) or observation.channel_id not in self._active_channel_ids:
            raise ValueError("unadmitted observation channel")
        if not self._identity_current(identity):
            return False
        when = observation.observation_time_ns
        if when < self._last_global or when <= self._last_times.get(observation.channel_id, -1):
            raise ValueError("duplicate or nonmonotonic sample timestamp")
        if when - self._started > self._limits.max_duration_ns:
            self.stop(token, reason="duration-capacity")
            return False
        cost = observation_payload_bytes(observation) + 1
        if self._payload_bytes + cost > self._limits.max_payload_bytes:
            self.stop(token, reason="payload-capacity")
            return False
        self._slots[self._count] = observation
        self._count += 1
        self._payload_bytes += cost
        self._last_times[observation.channel_id] = when
        self._last_global = when
        if self._count >= self._limits.max_samples:
            self.stop(token, reason="sample-capacity")
        elif when - self._started == self._limits.max_duration_ns:
            self.stop(token, reason="duration-capacity")
        return True

    def append_batch(self, token, observations, identity):
        """Append a complete host-update frame atomically, never a partial frame."""
        self._check_token(token)
        if self.state != RecorderState.RECORDING:
            raise ValueError("append_batch requires Recording")
        rows = _bounded_tuple(observations, self._limits.max_channels, "observation batch")
        if not rows or any(not isinstance(row, Observation) for row in rows):
            raise ValueError("typed complete observation batch required")
        ids = [row.channel_id for row in rows]
        if len(set(ids)) != len(ids) or set(ids) != self._active_channel_ids:
            raise ValueError("batch must cover every active channel exactly once")
        if len({row.observation_time_ns for row in rows}) != 1:
            raise ValueError("batch must represent one host observation update")
        when = rows[0].observation_time_ns
        if when < self._last_global or any(
            when <= self._last_times.get(row.channel_id, -1) for row in rows):
            raise ValueError("duplicate or nonmonotonic batch timestamp")
        if not self._identity_current(identity):
            return False
        cost = sum(observation_payload_bytes(row) + 1 for row in rows)
        reason = None
        if self._count + len(rows) > self._limits.max_samples:
            reason = "sample-capacity"
        elif when - self._started > self._limits.max_duration_ns:
            reason = "duration-capacity"
        elif self._payload_bytes + cost > self._limits.max_payload_bytes:
            reason = "payload-capacity"
        if reason is not None:
            self.interrupt(token, when, reason)
            return False
        for row in rows:
            self._slots[self._count] = row
            self._count += 1
            self._last_times[row.channel_id] = when
        self._payload_bytes += cost
        self._last_global = when
        if self._count == self._limits.max_samples:
            self.stop(token, reason="sample-capacity")
        elif when - self._started == self._limits.max_duration_ns:
            self.stop(token, reason="duration-capacity")
        return True

    def interrupt(self, token, observation_time_ns, reason, channel_ids=()):
        self._check_token(token)
        if self.state != RecorderState.RECORDING:
            return self.take
        _integer(observation_time_ns, "interruption time")
        if observation_time_ns < self._last_global:
            raise ValueError("interruption precedes last observation")
        gap = Gap(observation_time_ns, None, reason, channel_ids)
        if not set(gap.channel_ids) <= self._channel_ids:
            raise ValueError("unknown gap channel")
        # Only one terminating gap can be appended; its bounded metadata is
        # reserved independently from the sample payload accounting.
        self._gaps.append(gap)
        return self.stop(token, reason=reason)

    def _freeze(self, reason):
        return Take(
            self.token, self._identity, self._channels,
            self._started if self._started is not None else 0,
            self._frame_rate, self._starting_frame,
            tuple(self._slots[:self._count]), tuple(self._gaps),
            filters=self._filters, wall_clock_description=self._wall_description, stop_reason=reason,
        )

    def stop(self, token, *, reason="explicit-stop"):
        self._check_token(token)
        if self.state in (RecorderState.REVIEW, RecorderState.APPLIED, RecorderState.DISCARDED):
            return self.take
        if self.state != RecorderState.RECORDING:
            raise ValueError("stop requires Recording")
        self.take = self._freeze(reason)
        self.stop_reason = reason
        self.state = RecorderState.REVIEW
        return self.take

    def discard(self, token):
        self._check_token(token)
        if self.state == RecorderState.APPLIED:
            raise ValueError("discard cannot remove published scene animation")
        if self.state == RecorderState.DISCARDED:
            return self.take
        if self.state not in (RecorderState.ARMED, RecorderState.RECORDING, RecorderState.REVIEW):
            raise ValueError("no take to discard")
        self.take = self._freeze("discarded")
        self.stop_reason = "discarded"
        self.state = RecorderState.DISCARDED
        self._slots = []
        return self.take

    def mark_applied(self, token, publication_receipt):
        self._check_token(token)
        if self.state == RecorderState.APPLIED:
            if publication_receipt != self.publication_receipt:
                raise ValueError("conflicting publication receipt")
            return self.take
        if self.state != RecorderState.REVIEW or not self.take.observations:
            raise ValueError("application acknowledgement requires a nonempty reviewed take")
        if not isinstance(publication_receipt, str) or not publication_receipt:
            raise ValueError("successful gateway receipt required")
        self.publication_receipt = publication_receipt
        self.state = RecorderState.APPLIED
        return self.take
