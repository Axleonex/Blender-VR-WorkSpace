"""Bounded pure observations and caller-calibrated overload hysteresis."""
from collections import deque
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class Diagnostic:
    signal: str
    seconds: float
    failure: str | None = None

class Diagnostics:
    def __init__(self, capacity):
        if not isinstance(capacity,int) or not 1 <= capacity <= 4096:
            raise ValueError("Explicit bounded capacity 1-4096 required")
        self._records = deque(maxlen=capacity)

    def record(self, signal, seconds, failure=None):
        if not isfinite(seconds) or seconds < 0:
            raise ValueError("Finite nonnegative service cost required")
        self._records.append(Diagnostic(str(signal)[:80],seconds,str(failure)[:160] if failure is not None else None))

    @property
    def records(self):
        return tuple(self._records)

@dataclass(frozen=True)
class OverloadSettings:
    entry_seconds: float
    recovery_seconds: float
    sustained_recovery_seconds: float
    configuration_id: str
    measurement_reference: str

    def __post_init__(self):
        a,b,c = self.entry_seconds,self.recovery_seconds,self.sustained_recovery_seconds
        if not all(isfinite(x) for x in (a,b,c)) or not 0 <= b < a or c <= 0:
            raise ValueError("Measured entry > recovery >= 0 and sustained window > 0 required")
        if not all(isinstance(x,str) and x for x in (self.configuration_id,self.measurement_reference)):
            raise ValueError("Configuration and measurement provenance required")

class OverloadMonitor:
    def __init__(self, settings):
        self.settings = settings
        self.overloaded = False
        self.recovery_started = None
        self.last_time = None

    def observe(self, service_seconds, now):
        if not isfinite(service_seconds) or service_seconds < 0 or not isfinite(now) or (self.last_time is not None and now<self.last_time):
            raise ValueError("Finite cost and monotonic time required")
        self.last_time = now
        if not self.overloaded:
            if service_seconds >= self.settings.entry_seconds:
                self.overloaded = True
                self.recovery_started = None
                return "ENTER"
            return "NORMAL"
        if service_seconds <= self.settings.recovery_seconds:
            if self.recovery_started is None:
                self.recovery_started = now
            if now-self.recovery_started >= self.settings.sustained_recovery_seconds:
                self.overloaded = False
                self.recovery_started = None
                return "RECOVERED"
        else:
            self.recovery_started = None
        return "OVERLOADED"
