"""Report unusable observations and scheduled station access."""

from datetime import datetime, timedelta

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .coordinator import PackstationConfigEntry, PackstationCoordinator
from .entity import PackstationEntity
from .trip import STATION_TIMEZONE, schedule_state

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PackstationConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the freshness diagnostic and scheduled access."""
    async_add_entities(
        [StaleDataSensor(entry.runtime_data), AccessibleNowSensor(entry.runtime_data)]
    )


class StaleDataSensor(PackstationEntity, BinarySensorEntity):
    """A problem is reported when the source observation cannot be trusted."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "stale_data"

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        """Initialize the diagnostic entity."""
        super().__init__(coordinator, "stale_data")

    @property
    def is_on(self) -> bool:
        """Return true if the source timestamp is unusable or too old."""
        return not self.coordinator.data_is_fresh


class AccessibleNowSensor(PackstationEntity, BinarySensorEntity):
    """Whether DHL's regular weekly schedule allows access right now."""

    _attr_translation_key = "accessible_now"

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "accessible_now")

    def _schedule(self) -> tuple[str, int | None, str | None]:
        hours = self.coordinator.data.station_hours
        if hours is None:
            return "unknown", None, None
        return schedule_state(hours, dt_util.utcnow())

    @property
    def is_on(self) -> bool | None:
        """Stay unknown when DHL reports no usable schedule."""
        state = self._schedule()[0]
        return None if state == "unknown" else state in ("open", "always")

    @property
    def extra_state_attributes(self) -> dict:
        """Expose the next opening or closing time for automations."""
        attrs = super().extra_state_attributes
        state, offset, time = self._schedule()
        attrs["always_accessible"] = state == "always"
        attrs["next_change"] = None
        if offset is not None and time is not None:
            hour, minute = map(int, time.split(":"))
            local = dt_util.utcnow().astimezone(STATION_TIMEZONE)
            attrs["next_change"] = (
                local.replace(hour=hour, minute=minute, second=0, microsecond=0)
                + timedelta(days=offset)
            ).isoformat()
        return attrs

    async def async_added_to_hass(self) -> None:
        """Follow the clock without waiting for the next DHL request."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_time_change(self.hass, self._async_tick, second=0)
        )

    @callback
    def _async_tick(self, _now: datetime) -> None:
        self.async_write_ha_state()
