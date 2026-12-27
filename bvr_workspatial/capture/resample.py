"""Time-derived immutable output keys, with no source publication or filtering."""
from bisect import bisect_left
from dataclasses import dataclass
from fractions import Fraction
import math

from .schema import Pose, Take, Validity


@dataclass(frozen=True)
class ResampledSample:
    channel_id: str
    frame: Fraction
    observation_time_ns: Fraction
    pose: Pose
    validity: Validity
    provenance: str  # observed or interpolated
    bracket_times_ns: tuple
    segment_index: int = 0  # gateway must not join differing segments


def _slerp(a, b, ratio):
    dot = sum(x * y for x, y in zip(a, b))
    if dot < 0:
        b = tuple(-v for v in b)
        dot = -dot
    dot = min(1.0, max(-1.0, dot))
    if dot > 0.9995:
        q = tuple(x + ratio * (y - x) for x, y in zip(a, b))
    else:
        angle = math.acos(dot)
        sine = math.sin(angle)
        wa = math.sin((1 - ratio) * angle) / sine
        wb = math.sin(ratio * angle) / sine
        q = tuple(wa * x + wb * y for x, y in zip(a, b))
    norm = math.sqrt(sum(v * v for v in q))
    return tuple(v / norm for v in q)


def _gap_at(gap, channel, time):
    return (not gap.channel_ids or channel in gap.channel_ids) and (
        time >= gap.start_time_ns and
        (gap.end_time_ns is None or time < gap.end_time_ns))


def _gap_crosses(gap, channel, left, right):
    if gap.channel_ids and channel not in gap.channel_ids:
        return False
    # Gaps are [start, end). Even a zero-length explicit boundary splits
    # interpolation, while observed endpoints are retained unless inside a gap.
    if gap.start_time_ns == gap.end_time_ns:
        return left < gap.start_time_ns <= right
    return gap.start_time_ns < right and (
        gap.end_time_ns is None or gap.end_time_ns > left)


def resample_take(take, *, include_end=True, max_output_samples=1_000_000):
    """Emit a uniform rational grid and an optional exact fractional end key.

    No extrapolation, hold-last, or interpolation over INVALID samples/gaps.
    UNKNOWN observations stay UNKNOWN. Missing output keys represent missing
    data; a Blender gateway must split curves/segments before publication.
    """
    if not isinstance(take, Take):
        raise ValueError("typed Take required")
    if isinstance(max_output_samples, bool) or not isinstance(max_output_samples, int) or max_output_samples < 1:
        raise ValueError("positive output sample cap required")
    # Reconstruct to validate chronology even if an object was illicitly
    # modified using object.__setattr__ after frozen construction.
    Take.from_dict(take.to_dict())
    if not take.observations:
        return ()
    end = take.observations[-1].observation_time_ns
    origin = take.started_at_ns
    period = take.frame_rate.period_ns
    last_grid_index = (Fraction(end - origin) // period)
    grid_count = int(last_grid_index) + 1
    final_time = Fraction(origin) + last_grid_index * period
    extra_endpoint = include_end and final_time < end
    if (grid_count + int(extra_endpoint)) * len(take.channels) > max_output_samples:
        raise ValueError("resampling output exceeds admitted sample cap")
    times = [Fraction(origin) + index * period for index in range(grid_count)]
    if extra_endpoint:
        times.append(Fraction(end))
    output = []
    for channel in take.channels:
        samples = [o for o in take.observations if o.channel_id == channel.channel_id]
        if not samples:
            continue
        sample_times = [o.observation_time_ns for o in samples]
        invalid_times = [o.observation_time_ns for o in samples if o.validity == Validity.INVALID]
        previous_rotation = None
        previous_time = None
        segment_index = 0
        for time in times:
            if any(_gap_at(g, channel.channel_id, time) for g in take.gaps):
                previous_rotation = None
                continue
            index = bisect_left(sample_times, time)
            if index < len(samples) and sample_times[index] == time:
                sample = samples[index]
                if sample.validity == Validity.INVALID:
                    previous_rotation = None
                    continue
                pose, validity = sample.pose, sample.validity
                bracket = (sample.observation_time_ns, sample.observation_time_ns)
                provenance = "observed"
            elif index == 0 or index == len(samples):
                continue
            else:
                left, right = samples[index - 1], samples[index]
                if left.validity == Validity.INVALID or right.validity == Validity.INVALID:
                    previous_rotation = None
                    continue
                if any(_gap_crosses(g, channel.channel_id,
                                   left.observation_time_ns, right.observation_time_ns)
                       for g in take.gaps):
                    previous_rotation = None
                    continue
                ratio = float((time - left.observation_time_ns) /
                              (right.observation_time_ns - left.observation_time_ns))
                position = tuple((1 - ratio) * a + ratio * b
                                 for a, b in zip(left.pose.position, right.pose.position))
                pose = Pose(position, _slerp(left.pose.rotation, right.pose.rotation, ratio))
                validity = (Validity.VALID if left.validity == right.validity == Validity.VALID
                            else Validity.UNKNOWN)
                provenance = "interpolated"
                bracket = (left.observation_time_ns, right.observation_time_ns)
            invalid_between = False
            if previous_time is not None:
                invalid_index = bisect_left(invalid_times, previous_time)
                invalid_between = (invalid_index < len(invalid_times) and
                                   invalid_times[invalid_index] <= time)
            if previous_time is not None and (
                any(_gap_crosses(g, channel.channel_id, previous_time, time)
                    for g in take.gaps) or invalid_between
            ):
                segment_index += 1
                previous_rotation = None
            rotation = pose.rotation
            if previous_rotation and sum(a * b for a, b in zip(previous_rotation, rotation)) < 0:
                rotation = tuple(-v for v in rotation)
                pose = Pose(pose.position, rotation)
            previous_rotation = rotation
            previous_time = time
            frame = take.starting_frame + (time - origin) / period
            output.append(ResampledSample(channel.channel_id, frame, time, pose,
                                          validity, provenance, bracket, segment_index))
    return tuple(sorted(output, key=lambda o: (o.observation_time_ns, o.channel_id)))
