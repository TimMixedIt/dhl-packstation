"""Exercise departure-triggered package alarms through Home Assistant."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.dhl_packstation.const import DOMAIN

from .test_integration import setup

STATION = "1-67141189"


async def test_departure_waits_for_selected_person(hass, entry, mock_dhl, station):
    """Only leaving home with the selected person triggers a one-shot search."""
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    hass.states.async_set("person.alex", "home")
    hass.states.async_set("person.other", "home")
    await setup(hass, entry)
    station["liveStatus"]["freeCompartmentsM"] = 5
    await entry.runtime_data.async_refresh()
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "m": 2,
            "notifier": "mobile_app_test",
            "departure_person": "person.alex",
            "alarm_id": "trip",
        },
        blocking=True,
    )
    notify.assert_not_called()
    hass.states.async_set("person.other", "not_home")
    hass.states.async_set("person.alex", "unavailable")
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    notify.assert_not_called()
    hass.states.async_set("person.alex", "home")
    hass.states.async_set("person.alex", "work")
    await hass.async_block_till_done()
    notify.assert_awaited_once()
    hass.states.async_set("person.alex", "home")
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    notify.assert_awaited_once()
    assert hass.data[DOMAIN].alarms["trip"]["status"] == "matched"


async def test_departure_followup_and_expiry(hass, entry, mock_dhl, station, freezer):
    """Follow-up lasts thirty minutes and expires without a matching station."""
    hass.states.async_set("person.alex", "home")
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "xl": 99,
            "departure_person": "person.alex",
            "continue_after_departure": True,
            "alarm_id": "trip",
        },
        blocking=True,
    )
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    alarm = hass.data[DOMAIN].alarms["trip"]
    assert not alarm.get("departure_pending")
    assert dt_util.parse_datetime(alarm["expires_at"]) == dt_util.utcnow() + timedelta(
        minutes=30
    )
    freezer.tick(timedelta(minutes=31))
    await hass.data[DOMAIN]._async_deadline_reached(dt_util.utcnow())
    assert hass.data[DOMAIN].alarms["trip"]["status"] == "expired"


async def test_departure_rejects_missing_person(hass, entry, mock_dhl):
    """Unknown entity IDs cannot arm a search."""
    await setup(hass, entry)
    with pytest.raises(HomeAssistantError, match="existing person"):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {"stations": [STATION], "m": 1, "departure_person": "person.missing"},
            blocking=True,
        )


async def test_departure_without_followup_expires_on_no_match(hass, entry, mock_dhl):
    """A one-time departure check ends silently when no station fits."""
    hass.states.async_set("person.alex", "home")
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": [STATION], "xl": 99, "departure_person": "person.alex"},
        blocking=True,
    )
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].alarm["status"] == "expired"


async def test_departure_restores_armed_search(hass, entry, mock_dhl):
    """A restart restores the selected person's pending departure."""
    from custom_components.dhl_packstation.activity import PackstationActivity

    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    hass.states.async_set("person.alex", "home")
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "s": 1,
            "notifier": "mobile_app_test",
            "departure_person": "person.alex",
            "alarm_id": "restored",
        },
        blocking=True,
    )
    original = hass.data[DOMAIN]
    original._departure.stop()
    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert restored.alarms["restored"]["departure_pending"]
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    notify.assert_awaited_once()
    assert restored.alarms["restored"]["status"] == "matched"
    restored._departure.stop()


@pytest.mark.parametrize("outage", [False, True])
async def test_departure_prefers_larger_reserve(hass, entry, mock_dhl, outage):
    """Choose the better fitting station unless it is out of operation."""
    from dataclasses import replace
    from types import SimpleNamespace

    from .conftest import MockConfigEntry

    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    hass.states.async_set("person.alex", "home")
    await setup(hass, entry)
    coordinator = entry.runtime_data
    other_id = "13-27777606"
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id=other_id,
        data={"postal_code": "27777", "station_number": "606", "primary_key": other_id},
    )
    other.add_to_hass(hass)
    other.runtime_data = SimpleNamespace(
        last_update_success=True,
        max_age=coordinator.max_age,
        data=replace(
            coordinator.data,
            primary_key=other_id,
            compartments={"s": 0, "m": 99, "l": 0, "xl": 0},
            operating_status="out_of_operation" if outage else None,
        ),
    )
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION, other_id],
            "m": 1,
            "departure_person": "person.alex",
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    hass.states.async_set("person.alex", "not_home")
    await hass.async_block_till_done()
    assert hass.data[DOMAIN].alarm["match"] == (STATION if outage else other_id)
    notify.assert_awaited_once()
