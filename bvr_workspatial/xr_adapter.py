"""Provisional semantic input contract. No native session/action ownership yet.

Incoming role labels must already be physically verified by the future native
adapter. Definitions and synthetic coverage are not hardware mappings.
"""
from dataclasses import dataclass

COMMANDS = frozenset((
    "SELECT", "PLACE", "AIM", "FREE_GRAB", "PRECISION", "NUDGE", "APPLY",
    "CANCEL", "UNDO", "PARK", "RESUME", "DISCARD", "EXIT",
    "CALIBRATE", "REHEARSE", "ARM", "START", "STOP", "REVIEW", "SNAP_POSE",
    "EXTRUDE", "DAB", "CUE", "POSE_A", "POSE_B", "SHAPE", "FRAME", "ACT", "KEYS", "BODY"))
CANDIDATE_PROFILES = (
    "/interaction_profiles/oculus/touch_controller",
    "/interaction_profiles/valve/index_controller",
    "/interaction_profiles/htc/vive_controller",
    "/interaction_profiles/khr/simple_controller")
NATIVE_STATUS = "UNQUALIFIED"


@dataclass(frozen=True)
class SemanticEvent:
    session: str
    generation: int
    role: str
    command: str
    edge: str
    observation_ns: int
    event_id: tuple


class EdgeNormalizer:
    def __init__(self):
        self.identity = None
        self.held = {}
        self.released = set()
        self.last_observation_ns = -1
        self.serial = 0

    def reset(self, session, generation, profile):
        """Explicit trusted lifecycle transition, never inferred from input data."""
        if (not isinstance(session, str) or not session
                or type(generation) is not int or generation < 0
                or profile not in CANDIDATE_PROFILES):
            raise ValueError("Known candidate profile/session/generation required")
        if self.identity and session == self.identity[0] and generation < self.identity[1]:
            raise ValueError("Cannot regress generation within a session")
        self.identity = (session, generation, profile)
        self.held.clear()
        self.released.clear()
        self.last_observation_ns = -1

    def observe(self, session, generation, profile, observation_ns, states):
        identity = (session, generation, profile)
        if (not isinstance(session, str) or not session or type(generation) is not int
                or generation < 0 or type(observation_ns) is not int or observation_ns < 0):
            raise ValueError("Session/generation/monotonic observation required")
        if identity != self.identity:
            raise ValueError("Input identity differs from explicitly active lifecycle")
        if observation_ns <= self.last_observation_ns:
            raise ValueError("Duplicate or nonmonotonic input snapshot")
        # Validate whole input before advancing observation authority.
        # Hard cap is the finite semantic catalog for two roles. Do not consume
        # an unbounded generator or scan missing scene/controller collections.
        iterator = iter(states)
        states = []
        for _ in range(2 * len(COMMANDS) + 1):
            try:
                states.append(next(iterator))
            except StopIteration:
                break
        if len(states) > 2 * len(COMMANDS):
            raise ValueError("Semantic snapshot capacity exceeded")
        keys = set()
        for role, command, value in states:
            if role not in ("LEFT", "RIGHT") or command not in COMMANDS or type(value) is not bool:
                raise ValueError("Unknown role/semantic command/nonboolean state")
            if (role, command) in keys:
                raise ValueError("Duplicate command in snapshot")
            keys.add((role, command))
        # Missing previously-held input is a discontinuity, not an inferred release.
        missing = set(self.held) - keys
        for key in missing:
            self.held.pop(key, None)
            self.released.discard(key)
        events = []
        for role, command, value in states:
            key = (role, command)
            previous = self.held.get(key)
            self.held[key] = value
            if not value:
                self.released.add(key)
                edge = "RELEASE" if previous is True else None
            elif previous is False and key in self.released:
                self.released.discard(key)
                edge = "PRESS"
            else:
                edge = None
            if edge is not None:
                self.serial += 1
                events.append(SemanticEvent(session, generation, role, command, edge,
                                           observation_ns, (session, generation, self.serial)))
        self.last_observation_ns = observation_ns
        return tuple(events)


def menu_commands(role, profile):
    """Logical coverage only; native physical navigation/reach remains UNVERIFIED."""
    if role not in ("LEFT", "RIGHT") or profile not in CANDIDATE_PROFILES:
        raise ValueError("Unsupported candidate role/profile")
    return tuple(sorted(COMMANDS))
