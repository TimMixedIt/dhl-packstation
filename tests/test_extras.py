"""Exercise alarm events, device selection, diagnostics and the repair issue."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.dhl_packstation.const import DOMAIN
from custom_components.dhl_packstation.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import DETAIL_URL, async_fire_time_changed
from .test_integration import setup

STATION = "1-67141189"


def _events(hass):
    events = []
    hass.bus.async_listen(f"{DOMAIN}_alarm", lambda event: events.append(event.data))
    return events


async def test_match_event_for_a_picked_device(hass, entry, mock_dhl):
    """The action editor passes device IDs, and a match reaches automations."""
    hass.services.async_register("persistent_notification", "create", AsyncMock())
    await setup(hass, entry)
    events = _events(hass)
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    await hass.services.async_call(
        DOMAIN, "start_alarm", {"stations": [device.id], "s": 1}, blocking=True
    )
    await hass.async_block_till_done()
    [event] = events
    assert event["type"] == "match"
    assert event["station_id"] == STATION
    assert event["compartments"] == "1× S"
    assert "notifier" not in event
    with pytest.raises(HomeAssistantError, match="configured stations"):
        await hass.services.async_call(
            DOMAIN, "start_alarm", {"stations": ["a" * 32], "s": 1}, blocking=True
        )


async def test_ended_event(hass, entry, mock_dhl, freezer):
    """A search without a match is visible to automations too."""
    hass.services.async_register("persistent_notification", "create", AsyncMock())
    await setup(hass, entry)
    events = _events(hass)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": [STATION], "m": 99, "expires": "1h", "title": "Returns"},
        blocking=True,
    )
    freezer.tick(timedelta(hours=1, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert events == [{"type": "ended", "alarm_id": "default", "title": "Returns"}]


async def test_diagnostics_omit_the_location(hass, entry, mock_dhl):
    """A diagnostics download can be attached to a public issue."""
    await setup(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["station"]["location_type"] == "PACKSTATION"
    text = str(result)
    for private in (STATION, "67141", "Neuhofen", "Industriestr"):
        assert private not in text


async def test_issue_after_a_day_without_counts(
    hass, entry, mock_dhl, station, freezer
):
    """Report missing data only after a day, and clear the notice on recovery."""
    await setup(hass, entry)
    registry = ir.async_get(hass)
    issue = f"no_data_{entry.entry_id}"
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, status=503)
    await entry.runtime_data.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue) is None
    freezer.tick(timedelta(hours=25))
    await entry.runtime_data.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue) is not None

    station["liveStatus"]["sourceTimestamp"] = dt_util.utcnow().isoformat()
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await entry.runtime_data.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue) is None

    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    freezer.tick(timedelta(hours=26))
    await entry.runtime_data.async_refresh()
    assert registry.async_get_issue(DOMAIN, issue) is not None
    await hass.config_entries.async_remove(entry.entry_id)
    assert registry.async_get_issue(DOMAIN, issue) is None
