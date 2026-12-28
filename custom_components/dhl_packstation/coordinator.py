"""Fetch once for all station entities and expire old observations."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from time import monotonic

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .activity import PackstationActivity
from .api import PackstationClient, PackstationData, PackstationError, RateLimited
from .const import (
    CONF_MAX_AGE,
    CONF_POSTAL_CODE,
    CONF_PRIMARY_KEY,
    CONF_STATION_NUMBER,
    DEFAULT_MAX_AGE,
    DOMAIN,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
type PackstationConfigEntry = ConfigEntry[PackstationCoordinator]
NO_DATA_AFTER = timedelta(hours=24)


def no_data_issue_id(entry: ConfigEntry) -> str:
    """Return the repair issue of one station."""
    return f"no_data_{entry.entry_id}"


class PackstationCoordinator(DataUpdateCoordinator[PackstationData]):
    """Coordinate requests, errors, and freshness for a single station."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: PackstationConfigEntry,
        client: PackstationClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.entry = entry
        self.activity: PackstationActivity = hass.data[DOMAIN]
        self.max_age = timedelta(
            minutes=entry.options.get(CONF_MAX_AGE, DEFAULT_MAX_AGE)
        )
        self._cancel_expiry: Callable[[], None] | None = None
        self._paused_until = 0.0
        self._unusable_since: datetime | None = None

    @property
    def data_is_fresh(self) -> bool:
        """Check the source observation, not the time of our last request."""
        return self.data.is_fresh(dt_util.utcnow(), self.max_age)

    async def async_refresh_for_search(self) -> PackstationData | None:
        """Ask DHL now, falling back to the last successful response."""
        cached = self.data if self.last_update_success else None
        # A requested pause applies to searches too.
        if monotonic() >= self._paused_until:
            await self.async_refresh()
        return self.data if self.last_update_success else cached

    @callback
    def async_cancel_expiry(self) -> None:
        """Remove the expiry callback when replacing it or unloading."""
        if self._cancel_expiry is not None:
            self._cancel_expiry()
            self._cancel_expiry = None

    @callback
    def _expire_data(self, now: datetime) -> None:
        """Update availability at the expiry time without another HTTP request."""
        self._cancel_expiry = None
        self.async_update_listeners()

    @callback
    def _check_usable(self, data: PackstationData | None) -> None:
        """Raise a repair issue after a day without any current count."""
        now = dt_util.utcnow()
        issue_id = no_data_issue_id(self.entry)
        if (
            data is not None
            and data.is_fresh(now, self.max_age)
            and any(count is not None for count in data.compartments.values())
        ):
            self._unusable_since = None
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        since = self._unusable_since or now
        # An old DHL timestamp shows how long the data has been missing.
        if data is not None and data.source_timestamp is not None:
            since = min(since, data.source_timestamp + self.max_age)
        self._unusable_since = since
        if now - since >= NO_DATA_AFTER:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="no_data",
                translation_placeholders={"station": self.entry.title},
            )

    async def _async_update_data(self) -> PackstationData:
        """Fetch the station with the identifier verified during setup."""
        try:
            data = await self.client.async_get_station(
                self.entry.data[CONF_PRIMARY_KEY],
                self.entry.data[CONF_POSTAL_CODE],
                self.entry.data[CONF_STATION_NUMBER],
            )
        except RateLimited as err:
            self._paused_until = monotonic() + err.retry_after
            self._check_usable(None)
            raise UpdateFailed("DHL rate limit", retry_after=err.retry_after) from err
        except PackstationError as err:
            self._check_usable(None)
            raise UpdateFailed(str(err)) from err
        self._check_usable(data)
        self.async_cancel_expiry()
        if data.is_fresh(dt_util.utcnow(), self.max_age):
            self._cancel_expiry = async_track_point_in_utc_time(
                self.hass, self._expire_data, data.source_timestamp + self.max_age
            )
        await self.activity.async_observe(data, self.max_age)
        return data
