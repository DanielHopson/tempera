"""Which house mode is on, its end time, bookings ahead, and getting ready for the end. Pure.

"schedule" is the normal week; every other mode id is one from engine/modes.py. A mode may carry an end time:
rooms it changes start warming early enough to be at their scheduled temperature by then."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

SCHEDULE = "schedule"


def _dt(v):
    return datetime.fromisoformat(v) if v else None


@dataclass(frozen=True)
class Booking:
    id: str
    mode: str
    start: datetime
    end: datetime

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "mode": self.mode, "start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass(frozen=True)
class HouseState:
    mode: str = SCHEDULE
    until: datetime | None = None  # when the mode ends by itself
    warming: tuple[str, ...] = ()  # rooms that have started warming for the end
    returned: datetime | None = None  # the end time of a mode that has just ended
    bookings: tuple[Booking, ...] = ()
    paused_until: datetime | None = None  # all heating off (frost protection) until then, whatever the mode

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "until": self.until.isoformat() if self.until else None,
                "warming": list(self.warming), "returned": self.returned.isoformat() if self.returned else None,
                "bookings": [b.to_dict() for b in self.bookings],
                "paused_until": self.paused_until.isoformat() if self.paused_until else None}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "HouseState":
        return cls(raw.get("mode", SCHEDULE), _dt(raw.get("until")), tuple(raw.get("warming", ())),
                   _dt(raw.get("returned")),
                   tuple(Booking(b["id"], b["mode"], _dt(b["start"]), _dt(b["end"])) for b in raw.get("bookings", ())),
                   _dt(raw.get("paused_until")))


def set_mode(state: HouseState, mode: str, until: datetime | None, now: datetime) -> HouseState:
    if until is not None:
        if mode == SCHEDULE:
            raise ValueError("the schedule has no end time")
        if until <= now:
            raise ValueError("that end time has already passed")
    return HouseState(mode, until, bookings=state.bookings, paused_until=state.paused_until)


def book(state: HouseState, mode: str, start: datetime, end: datetime, now: datetime) -> HouseState:
    if mode == SCHEDULE:
        raise ValueError("choose a mode to book")
    if end <= now or end <= start:
        raise ValueError("the end must be after the start, and not in the past")
    for b in state.bookings:
        if start < b.end and b.start < end:
            raise ValueError(f"that overlaps a booking from {b.start:%a %d %b %H:%M}")
    number = 1 + max((int(b.id) for b in state.bookings if b.id.isdigit()), default=0)
    return replace(state, bookings=tuple(sorted((*state.bookings, Booking(str(number), mode, start, end)),
                                                key=lambda b: b.start)))


def cancel_booking(state: HouseState, booking_id: str) -> HouseState:
    if booking_id not in {b.id for b in state.bookings}:
        raise ValueError("there is no such booking")
    return replace(state, bookings=tuple(b for b in state.bookings if b.id != booking_id))


def advance(state: HouseState, now: datetime, grace_minutes: float) -> HouseState:
    """End a mode at its end time, start a booking that is due, and forget the end after the grace period."""
    if state.mode != SCHEDULE and state.until is not None and now >= state.until:
        state = HouseState(SCHEDULE, returned=state.until, bookings=state.bookings, paused_until=state.paused_until)
    for b in state.bookings:
        if b.start <= now:
            rest = tuple(x for x in state.bookings if x.id != b.id)
            state = replace(state, bookings=rest) if b.end <= now else HouseState(b.mode, b.end, bookings=rest, paused_until=state.paused_until)
    if state.returned is not None and now >= state.returned + timedelta(minutes=grace_minutes):
        state = replace(state, returned=None)
    if state.paused_until is not None and now >= state.paused_until:
        state = replace(state, paused_until=None)
    return state


PAUSE_MIN_MINUTES = 5
PAUSE_MAX_MINUTES = 60 * 24 * 60


def pause(state: HouseState, minutes: float, now: datetime) -> HouseState:
    """Turn all heating off (frost protection) for a while. The mode underneath is kept."""
    if not PAUSE_MIN_MINUTES <= minutes <= PAUSE_MAX_MINUTES:
        raise ValueError("heating can be turned off for 5 minutes to 60 days")
    return replace(state, paused_until=now + timedelta(minutes=minutes))


def resume(state: HouseState) -> HouseState:
    return replace(state, paused_until=None)
