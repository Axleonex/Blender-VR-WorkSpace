"""Provisional prepared proxy picking; no GPU, Blender scans or source writes."""
from dataclasses import dataclass
import math
from .coordinates import Pose


def _vec(value):
    result = tuple(float(x) for x in value)
    if len(result) != 3 or not all(math.isfinite(x) for x in result):
        raise ValueError("Expected a finite xyz vector")
    return result


@dataclass(frozen=True)
class Proxy:
    source_id: str
    revision: str
    center: tuple
    radius: float

    def __post_init__(self):
        object.__setattr__(self, "center", _vec(self.center))
        if (not isinstance(self.source_id, str) or not self.source_id
                or not isinstance(self.revision, str) or not self.revision):
            raise ValueError("Stable prepared source/revision required")
        if not math.isfinite(self.radius) or self.radius <= 0:
            raise ValueError("Positive scene-unit radius required")


@dataclass(frozen=True)
class Pick:
    source_id: str
    revision: str
    distance: float


class PreparedPicking:
    def __init__(self, proxies, capacity):
        if type(capacity) is not int or capacity <= 0:
            raise ValueError("Positive prepared proxy capacity required")
        iterator = iter(proxies)
        proxies = []
        for _ in range(capacity + 1):
            try:
                proxies.append(next(iterator))
            except StopIteration:
                break
        proxies = tuple(proxies)
        if len(proxies) > capacity or not all(isinstance(p, Proxy) for p in proxies):
            raise ValueError("Prepared proxy capacity exceeded")
        if len({p.source_id for p in proxies}) != len(proxies):
            raise ValueError("Duplicate stable source identity")
        self.proxies = proxies

    def pick(self, origin, direction, max_distance):
        origin, direction = _vec(origin), _vec(direction)
        scale = max(abs(x) for x in direction)
        if scale == 0 or not math.isfinite(max_distance) or max_distance <= 0:
            raise ValueError("Finite positive ray range/nonzero direction required")
        scaled = tuple(x/scale for x in direction)
        norm = math.hypot(*scaled)
        direction = tuple(x/norm for x in scaled)
        best = None
        for proxy in self.proxies:
            relative = tuple(a-b for a, b in zip(origin, proxy.center))
            b = sum(a*d for a, d in zip(relative, direction))
            c = sum(a*a for a in relative) - proxy.radius**2
            discriminant = b*b-c
            if discriminant < 0:
                continue
            distances = (-b-math.sqrt(discriminant), -b+math.sqrt(discriminant))
            distance = next((t for t in distances if 0 <= t <= max_distance), None)
            if distance is not None and (best is None or distance < best.distance):
                best = Pick(proxy.source_id, proxy.revision, distance)
        return best


@dataclass(frozen=True)
class Feedback:
    session: str
    generation: int
    status: str
    preview: object = None
    unsupported: tuple = ()
    persistence: str = "Not applied"

    def __post_init__(self):
        if (not isinstance(self.session, str) or not self.session
                or type(self.generation) is not int or self.generation < 0
                or not isinstance(self.status, str)
                or not isinstance(self.persistence, str)):
            raise ValueError("Immutable feedback metadata required")
        if self.preview is not None and not isinstance(self.preview, Pose):
            raise ValueError("Feedback preview must be an immutable core Pose")
        iterator = iter(self.unsupported)
        unsupported = []
        for _ in range(33):
            try:
                unsupported.append(next(iterator))
            except StopIteration:
                break
        if len(unsupported) > 32:
            raise ValueError("Feedback label capacity exceeded")
        unsupported = tuple(unsupported)
        if not all(isinstance(item, str) for item in unsupported):
            raise ValueError("Unsupported labels must be immutable strings")
        object.__setattr__(self, "unsupported", unsupported)

    def for_eye(self, eye):
        if eye not in ("LEFT", "RIGHT"):
            raise ValueError("Unknown eye")
        return self  # Same cached content; native eye matrices are a later binding.
