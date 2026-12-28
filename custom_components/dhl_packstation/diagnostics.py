"""Diagnostics without anything that locates the station."""

from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import PackstationConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PackstationConfigEntry
) -> dict[str, Any]:
    """List only fields that are safe to attach to a public bug report."""
    coordinator = entry.runtime_data
    data = coordinator.data
    activity = hass.data[DOMAIN]
    key = data.primary_key
    statuses = [alarm.get("status") for alarm in activity.alarms.values()]
    return {
        "options": dict(entry.options),
        "last_update_success": coordinator.last_update_success,
        "last_error": str(coordinator.last_exception or ""),
        "data_is_fresh": coordinator.data_is_fresh,
        "station": {
            "location_type": data.location_type,
            "compartments": data.compartments,
            "source_timestamp": data.source_timestamp
            and data.source_timestamp.isoformat(),
            "operating_status": data.operating_status,
            "operating_status_raw": data.operating_status_raw,
            "station_controls": data.station_controls,
            "station_hours": data.station_hours
            and {
                "kind": data.station_hours.kind,
                "weekdays": data.station_hours.weekdays,
            },
            "capacity": data.capacity,
            "model": data.model,
            "services": list(data.services),
            "has_coordinates": data.coordinates is not None,
        },
        "history_days": {
            "totals": len(activity.history.get(key, {})),
            "sizes": len(activity.size_history.get(key, {})),
            "counts": len(activity.count_history.get(key, {})),
        },
        "searches": {status: statuses.count(status) for status in set(statuses)},
    }
