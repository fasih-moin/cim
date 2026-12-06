"""Auto-disconnect measurements (design §6): what the broker's watchdog knows per connection.

Time is the broker's own monotonic clock, passed in by the caller, so tests control it and a
wall-clock change never starts or stops a timer. This module only measures and says what is
due. The broker owns every action (disconnect, quarantine) and records it.

- **Idle:** no admitted call for `idle_timeout_s` since the connection opened or last called.
- **Rate:** more than `calls_per_minute` call starts in a sliding 60-second window.
- **Budget:** more than `max_calls_per_session` calls by one worker session to one connection.
  Session budgets are kept by the broker, not here, so a reconnect does not reset them.
- **Re-check:** `recheck_interval_s` after the last integrity check, whatever triggered it.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from cim.connections.config import Thresholds

Clock = Callable[[], float]
WINDOW_S = 60.0
WATCH_INTERVAL_S = 1.0  # how often the broker's watchdog looks at every open connection

Limit = Literal["rate_limit", "call_budget_exhausted"]


@dataclass
class Meter:
    """One open connection's activity, in seconds on the broker's monotonic clock."""

    opened: float
    last_activity: float
    last_recheck: float
    recent: deque[float] = field(default_factory=deque)  # call starts inside the window

    @classmethod
    def start(cls, now: float) -> Meter:
        return cls(opened=now, last_activity=now, last_recheck=now)

    def calls_in_window(self, now: float) -> int:
        while self.recent and self.recent[0] <= now - WINDOW_S:
            self.recent.popleft()
        return len(self.recent)

    def admit(self, now: float, session_calls: int, limits: Thresholds) -> Limit | None:
        """Count one call that starts now, or say which limit it would break (nothing counted)."""
        if self.calls_in_window(now) >= limits.calls_per_minute:
            return "rate_limit"
        if session_calls >= limits.max_calls_per_session:
            return "call_budget_exhausted"
        self.recent.append(now)
        self.last_activity = now
        return None

    def idle(self, now: float, limits: Thresholds) -> bool:
        return now - self.last_activity >= limits.idle_timeout_s

    def recheck_due(self, now: float, limits: Thresholds) -> bool:
        return now - self.last_recheck >= limits.recheck_interval_s

    def counters(self, now: float) -> dict[str, int]:
        """For `connection.disconnected`: what the watchdog saw when it acted."""
        return {
            "calls_last_minute": self.calls_in_window(now),
            "idle_s": int(now - self.last_activity),
            "connected_s": int(now - self.opened),
        }
