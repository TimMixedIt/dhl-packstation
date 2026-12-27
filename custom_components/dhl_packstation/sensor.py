"""Free compartments, the DHL observation timestamp and station details."""

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.util import dt as dt_util

from .activity import SIGNAL_ALARM_UPDATED
from .api import WEEKDAYS
from .const import COMPARTMENTS
from .coordinator import PackstationConfigEntry, PackstationCoordinator
from .entity import PackstationEntity
from .trip import STATION_TIMEZONE

PARALLEL_UPDATES = 0
UTILIZATION_LEVELS = {1: "low", 2: "medium", 3: "high"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PackstationConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add entities sharing a single coordinator."""
    async_add_entities(
        [
            *(CompartmentSensor(entry.runtime_data, size) for size in COMPARTMENTS),
            SourceTimestampSensor(entry.runtime_data),
            TotalSensor(entry.runtime_data),
            OperatingStatusSensor(entry.runtime_data),
            UtilizationTodaySensor(entry.runtime_data),
            CapacitySensor(entry.runtime_data),
            ServicesSensor(entry.runtime_data),
        ]
    )


class CompartmentSensor(PackstationEntity, SensorEntity):
    """The exact number of free compartments for one size."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: PackstationCoordinator, size: str) -> None:
        """Initialize one compartment size."""
        super().__init__(coordinator, f"free_{size}")
        self._size = size
        self._attr_translation_key = f"free_{size}"

    @property
    def available(self) -> bool:
        """Do not present old, missing, or invalid counts as current data."""
        return (
            super().available
            and self.coordinator.data_is_fresh
            and self.native_value is not None
        )

    @property
    def native_value(self) -> int | None:
        """Return the count; zero is a valid observation."""
        return self.coordinator.data.compartments[self._size]


class SourceTimestampSensor(PackstationEntity, SensorEntity):
    """Keep the original timestamp visible even when counts expire."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "source_timestamp"
    _unrecorded_attributes = frozenset({"availability_windows"})

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        """Initialize the timestamp entity."""
        super().__init__(coordinator, "source_timestamp")

    @property
    def native_value(self) -> datetime | None:
        """Return the time of DHL's observation, not our HTTP request."""
        return self.coordinator.data.source_timestamp

    @property
    def extra_state_attributes(self) -> dict:
        """Expose station metadata even without a live observation."""
        attrs = super().extra_state_attributes
        data = self.coordinator.data
        attrs["alarm"] = self.coordinator.activity.alarm_state
        if forecast := data.weekday_utilization:
            attrs["dhl_weekday_utilization"] = forecast
        if data.operating_status is not None:
            attrs["operating_status"] = data.operating_status
        if data.capacity is not None:
            attrs["capacity"] = data.capacity
        if data.station_controls is not None:
            attrs["station_controls"] = data.station_controls
        if hours := data.station_hours:
            attrs["station_hours"] = {"kind": hours.kind, "weekdays": hours.weekdays}
        if data.collection_times:
            attrs["collection_times"] = data.collection_times
        if windows := self.coordinator.activity.availability_windows(data.primary_key):
            attrs["availability_windows"] = windows
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_ALARM_UPDATED, self.async_write_ha_state
            )
        )


class TotalSensor(CompartmentSensor):
    """Expose the complete total, weekly trend, and station location."""

    _unrecorded_attributes = frozenset({"package_availability_history"})

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "total")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.total

    @property
    def extra_state_attributes(self) -> dict:
        attrs = super().extra_state_attributes
        data = self.coordinator.data
        activity = self.coordinator.activity
        attrs.update(week=activity.week(data.primary_key), alarm=activity.alarm_state)
        if history := activity.package_availability_history(data.primary_key):
            attrs["package_availability_history"] = history
        if data.coordinates is not None:
            attrs["latitude"], attrs["longitude"] = data.coordinates
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_ALARM_UPDATED, self.async_write_ha_state
            )
        )


class OperatingStatusSensor(PackstationEntity, SensorEntity):
    """Whether DHL reports the locker as in operation."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["in_operation", "out_of_operation"]
    _attr_translation_key = "operating_status"

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "operating_status")

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.operating_status

    @property
    def extra_state_attributes(self) -> dict:
        """Keep DHL's wording available when it is not a known state."""
        attrs = super().extra_state_attributes
        attrs["dhl_status"] = self.coordinator.data.operating_status_raw
        return attrs


class UtilizationTodaySensor(PackstationEntity, SensorEntity):
    """DHL's expected utilization for the station's current weekday."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(UTILIZATION_LEVELS.values())
    _attr_translation_key = "utilization_today"

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "utilization_today")

    @property
    def native_value(self) -> str | None:
        weekday = WEEKDAYS[dt_util.utcnow().astimezone(STATION_TIMEZONE).weekday()]
        level = (self.coordinator.data.weekday_utilization or {}).get(weekday)
        return None if level is None else UTILIZATION_LEVELS[level]

    async def async_added_to_hass(self) -> None:
        """Update at Germany's midnight without waiting for the coordinator."""
        await super().async_added_to_hass()
        # Midnight in Germany falls at 22:00 or 23:00 UTC.
        self.async_on_remove(
            async_track_utc_time_change(
                self.hass, self._async_tick, hour=[22, 23], minute=0, second=0
            )
        )

    @callback
    def _async_tick(self, now: datetime) -> None:
        if now.astimezone(STATION_TIMEZONE).hour == 0:
            self.async_write_ha_state()


class CapacitySensor(PackstationEntity, SensorEntity):
    """The total number of compartments, free or occupied."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "capacity"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "capacity")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.capacity

    @property
    def extra_state_attributes(self) -> dict:
        attrs = super().extra_state_attributes
        attrs["model"] = self.coordinator.data.model
        return attrs


class ServicesSensor(PackstationEntity, SensorEntity):
    """The number of services, with DHL's codes as attributes."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "services"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: PackstationCoordinator) -> None:
        super().__init__(coordinator, "services")

    @property
    def native_value(self) -> int | None:
        """An absent list is unknown, not a station without services."""
        return len(self.coordinator.data.services) or None

    @property
    def extra_state_attributes(self) -> dict:
        attrs = super().extra_state_attributes
        attrs["services"] = list(self.coordinator.data.services)
        attrs["accessibility"] = list(self.coordinator.data.accessibility)
        return attrs
