"""The single gate every write to the house must go through.

In Observe mode nothing is sent: the call is logged as a WOULD_CALL event instead. Keeping this in one
place makes 'observe never writes' easy to test and to trust.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Awaitable, Callable

from .events import EventLog
from .models import Event, EventKind, Mode

# do_call(domain, service, data) -> awaitable; supplied by the Home Assistant glue.
DoCall = Callable[[str, str, dict[str, Any]], Awaitable[None]]


class WriteGuard:
    def __init__(
        self,
        do_call: DoCall,
        log: EventLog,
        hub_mode: Callable[[], Mode],
        room_mode: Callable[[str | None], Mode],
        now: Callable[[], datetime],
    ) -> None:
        self._do_call = do_call
        self._log = log
        self._hub_mode = hub_mode
        self._room_mode = room_mode
        self._now = now

    def allowed(self, room: str | None) -> bool:
        """A write is allowed only when the hub AND the room are Active."""
        if self._hub_mode() is not Mode.ACTIVE:
            return False
        return room is None or self._room_mode(room) is Mode.ACTIVE

    async def call(
        self,
        domain: str,
        service: str,
        data: dict[str, Any],
        *,
        room: str | None = None,
        reason: str = "",
    ) -> bool:
        """Send the service call if allowed. Returns True if it was sent."""
        if not self.allowed(room):
            self._log.append(
                Event(
                    ts=self._now(),
                    kind=EventKind.WOULD_CALL,
                    room=room,
                    reason=reason,
                    message=f"Observe: would call {domain}.{service} {data}",
                    data={"domain": domain, "service": service, "service_data": data},
                )
            )
            return False
        await self._do_call(domain, service, data)
        return True
