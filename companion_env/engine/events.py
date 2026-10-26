"""Discrete-event scheduler over a simulated clock."""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo


@dataclass(order=True)
class Event:
    fire_at: float
    seq: int
    type: str = field(compare=False)
    source: str = field(compare=False, default="env")
    payload: dict = field(compare=False, default_factory=dict)


class SimClock:
    def __init__(self, start: datetime):
        if start.tzinfo is None:
            raise ValueError("start time must be timezone-aware")
        self.tz: tzinfo = start.tzinfo
        self.now: float = start.timestamp()

    def advance(self, seconds: float) -> None:
        self.now += max(0.0, seconds)

    def dt(self, t: float | None = None) -> datetime:
        return datetime.fromtimestamp(self.now if t is None else t, self.tz)

    def iso(self, t: float | None = None) -> str:
        return self.dt(t).isoformat(timespec="minutes")

    def parse(self, value: str | float | int, base: float | None = None) -> float:
        """Parse ISO timestamps, 'HH:MM' (today, sim tz) or relative '+90m' / '+2h' / '+1d'."""
        if isinstance(value, (int, float)):
            return float(value)
        value = value.strip()
        base = self.now if base is None else base
        if value.startswith("+"):
            unit = value[-1]
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
            return base + float(value[1:-1]) * mult
        if len(value) == 5 and value[2] == ":":
            hh, mm = int(value[:2]), int(value[3:])
            return self.dt(base).replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp()
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=self.tz)
        return parsed.timestamp()

    def minutes_of_day(self, t: float) -> int:
        d = self.dt(t)
        return d.hour * 60 + d.minute

    def next_time_of_day(self, t: float, hhmm: str) -> float:
        """First instant >= t whose wall-clock time is hhmm."""
        d = self.dt(t)
        hh, mm = map(int, hhmm.split(":"))
        cand = d.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cand.timestamp() < t:
            cand += timedelta(days=1)
        return cand.timestamp()


def in_window(minute: int, start: str, end: str) -> bool:
    """Is minute-of-day inside [start, end)? Handles windows wrapping midnight."""
    s = int(start[:2]) * 60 + int(start[3:])
    e = int(end[:2]) * 60 + int(end[3:])
    return s <= minute < e if s <= e else (minute >= s or minute < e)


class EventQueue:
    def __init__(self):
        self._heap: list[Event] = []
        self._seq = itertools.count()

    def push(self, fire_at: float, type: str, source: str = "env", **payload) -> Event:
        ev = Event(fire_at, next(self._seq), type, source, payload)
        heapq.heappush(self._heap, ev)
        return ev

    def peek_time(self) -> float | None:
        return self._heap[0].fire_at if self._heap else None

    def pop(self) -> Event:
        return heapq.heappop(self._heap)

    def pending(self, type: str | None = None, **match) -> list[Event]:
        return [
            e
            for e in self._heap
            if (type is None or e.type == type) and all(e.payload.get(k) == v for k, v in match.items())
        ]

    def __len__(self) -> int:
        return len(self._heap)
