"""Start selected package searches when a person leaves the home zone."""

from collections.abc import Callable
from datetime import datetime, timedelta

from homeassistant.const import STATE_HOME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

DEPARTURE_WINDOW = timedelta(minutes=30)


class DepartureListener:
    """Track only the people selected for armed searches."""

    def __init__(self, hass: HomeAssistant, on_leave: Callable[[str], None]) -> None:
        self.hass = hass
        self.on_leave = on_leave
        self._unsubscribe: Callable[[], None] | None = None
        self._people: set[str] = set()

    @callback
    def update(self, people: set[str]) -> None:
        """Replace the subscription when the set of people changes."""
        if people == self._people:
            return
        self.stop()
        self._people = people
        if people:
            self._unsubscribe = async_track_state_change_event(
                self.hass, list(people), self._changed
            )

    @callback
    def stop(self, _event: Event | None = None) -> None:
        """Remove the listener."""
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        self._people = set()

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        old = event.data["old_state"]
        new = event.data["new_state"]
        if old is None or new is None:
            return
        if old.state == STATE_HOME and new.state not in (
            STATE_HOME,
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
        ):
            self.on_leave(event.data["entity_id"])


def departure_deadline(now: datetime) -> datetime:
    """Bound the search after leaving home."""
    return dt_util.as_utc(now) + DEPARTURE_WINDOW
