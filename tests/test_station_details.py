"""Check operating status, scheduled access and other station details."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.dhl_packstation.api import _operating_status
from custom_components.dhl_packstation.const import DOMAIN

from .conftest import DETAIL_URL, async_fire_time_changed

DETAILS = {
    "pfServicetypes": ["PARCEL_PICKUP", "PARCEL_ACCEPTANCE", "bad code", 3],
    "pfAccessibilitytypes": ["ACCESS"],
    "pfOtherinfos": [
        {"type": "packstation_betriebsstatus", "content": "in Betrieb"},
        {"type": "capacity", "content": "75"},
        {"type": "packstation_model", "content": "KEBA LPS"},
        {"type": "packstn_utilization_fri", "content": "3"},
    ],
}


def access(start, end):
    return [
        {"type": "ACCESS_TIME", "weekday": day, "timeFrom": start, "timeTo": end}
        for day in range(1, 8)
    ]


def entity_id(hass, key, domain="sensor"):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"1-67141189_{key}")


def get_state(hass, key, domain="sensor"):
    return hass.states.get(entity_id(hass, key, domain))


async def enable_diagnostics(hass, entry):
    registry = er.async_get(hass)
    for key in ("capacity", "services"):
        registered = registry.async_get(entity_id(hass, key))
        assert registered.disabled_by == er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(registered.entity_id) is None
        registry.async_update_entity(registered.entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def setup(hass, entry, aioclient_mock, station):
    aioclient_mock.get(DETAIL_URL, json=station)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("inBetrieb", "in_operation"),
        ("in Betrieb", "in_operation"),
        ("außer Betrieb", "out_of_operation"),
        ("nichtInBetrieb", "out_of_operation"),
        ("Wartung", None),
        ("", None),
        (None, None),
    ],
)
def test_operating_status(raw, expected):
    assert _operating_status(raw) == expected


async def test_details(hass, entry, aioclient_mock, station):
    await setup(hass, entry, aioclient_mock, {**station, **DETAILS})
    status = get_state(hass, "operating_status")
    assert status.state == "in_operation"
    assert status.attributes["dhl_status"] == "in Betrieb"
    stamp = get_state(hass, "source_timestamp")
    assert stamp.attributes["operating_status"] == "in_operation"
    assert stamp.attributes["capacity"] == 75
    await enable_diagnostics(hass, entry)
    capacity = get_state(hass, "capacity")
    assert capacity.state == "75"
    assert capacity.attributes["model"] == "KEBA LPS"
    # The frozen time is Friday 01:00 in Germany.
    assert get_state(hass, "utilization_today").state == "high"
    services = get_state(hass, "services")
    assert services.state == "2"
    assert services.attributes["services"] == ["PARCEL_ACCEPTANCE", "PARCEL_PICKUP"]
    assert services.attributes["accessibility"] == ["ACCESS"]


async def test_live_status_takes_precedence(hass, entry, aioclient_mock, station):
    station["liveStatus"]["operatingStatus"] = "Wartung"
    await setup(hass, entry, aioclient_mock, {**station, **DETAILS})
    status = get_state(hass, "operating_status")
    assert status.state == "unknown"
    assert status.attributes["dhl_status"] == "Wartung"


async def test_missing_details_are_unknown(hass, entry, aioclient_mock, station):
    station["pfOtherinfos"] = [{"type": "capacity", "content": "0"}]
    await setup(hass, entry, aioclient_mock, station)
    await enable_diagnostics(hass, entry)
    for key in ("operating_status", "capacity", "utilization_today", "services"):
        assert get_state(hass, key).state == "unknown"
    accessible = get_state(hass, "accessible_now", "binary_sensor")
    assert accessible.state == "unknown"
    assert accessible.attributes["next_change"] is None


async def test_access_follows_the_clock(hass, entry, aioclient_mock, station, freezer):
    station["pfTimeinfos"] = access("06:00", "22:00")
    await setup(hass, entry, aioclient_mock, station)
    closed = get_state(hass, "accessible_now", "binary_sensor")
    assert closed.state == "off"
    assert closed.attributes["next_change"] == "2026-11-13T06:00:00+01:00"
    entry.runtime_data._unschedule_refresh()
    now = dt_util.parse_datetime("2026-11-13T05:00:00+00:00")
    freezer.move_to(now)
    async_fire_time_changed(hass, now)
    await hass.async_block_till_done()
    accessible = get_state(hass, "accessible_now", "binary_sensor")
    assert accessible.state == "on"
    assert accessible.attributes["next_change"] == "2026-11-13T22:00:00+01:00"
    assert aioclient_mock.call_count == 1


async def test_always_accessible(hass, entry, aioclient_mock, station):
    station["pfTimeinfos"] = access("00:00", "24:00")
    await setup(hass, entry, aioclient_mock, station)
    accessible = get_state(hass, "accessible_now", "binary_sensor")
    assert accessible.state == "on"
    assert accessible.attributes["always_accessible"] is True
    assert accessible.attributes["next_change"] is None


def test_icons_match_translated_entities():
    root = Path(__file__).parents[1] / "custom_components/dhl_packstation"
    icons = json.loads((root / "icons.json").read_text("utf-8"))["entity"]
    names = json.loads((root / "translations/en.json").read_text("utf-8"))["entity"]
    for domain, entities in icons.items():
        assert entities.keys() <= names[domain].keys()
    assert icons["sensor"].keys() == names["sensor"].keys()


async def test_business_hours_do_not_establish_station_access(
    hass, entry, aioclient_mock, station
):
    station["pfTimeinfos"] = [
        {**row, "type": "OPENINGHOUR"} for row in access("00:00", "24:00")
    ]
    await setup(hass, entry, aioclient_mock, station)
    accessible = get_state(hass, "accessible_now", "binary_sensor")
    assert accessible.state == "unknown"
    assert accessible.attributes["next_change"] is None
    assert (
        get_state(hass, "source_timestamp").attributes["station_hours"]["kind"]
        == "opening"
    )


@pytest.mark.parametrize(
    ("before", "midnight"),
    [
        ("2026-11-13T22:59:00+00:00", "2026-11-13T23:00:00+00:00"),
        ("2026-07-17T21:59:00+00:00", "2026-07-17T22:00:00+00:00"),
    ],
)
async def test_utilization_updates_at_german_midnight(
    hass, entry, aioclient_mock, station, freezer, before, midnight
):
    freezer.move_to(before)
    station["liveStatus"]["sourceTimestamp"] = before
    station["pfOtherinfos"] = [
        {"type": "packstn_utilization_fri", "content": "3"},
        {"type": "packstn_utilization_sat", "content": "1"},
    ]
    await setup(hass, entry, aioclient_mock, station)
    assert get_state(hass, "utilization_today").state == "high"
    entry.runtime_data._unschedule_refresh()
    now = dt_util.parse_datetime(midnight)
    freezer.move_to(now)
    async_fire_time_changed(hass, now)
    await hass.async_block_till_done()
    assert aioclient_mock.call_count == 1
    assert get_state(hass, "utilization_today").state == "low"


@pytest.mark.parametrize("departure", [False, True])
async def test_outage_waits_for_recovery_before_notifying(
    hass, entry, aioclient_mock, station, departure
):
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    hass.states.async_set("person.alex", "home")
    station["liveStatus"]["operatingStatus"] = "außer Betrieb"
    station["liveStatus"]["freeCompartmentsM"] = 5
    await setup(hass, entry, aioclient_mock, station)
    assert get_state(hass, "operating_status").state == "out_of_operation"
    params = (
        {"departure_person": "person.alex", "continue_after_departure": True}
        if departure
        else {}
    )
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": ["1-67141189"], "m": 2, "notifier": "mobile_app_test", **params},
        blocking=True,
    )
    if departure:
        hass.states.async_set("person.alex", "not_home")
        await hass.async_block_till_done()
    notify.assert_not_awaited()
    assert hass.data[DOMAIN].alarm["status"] == "waiting"
    assert "1-67141189" not in hass.data[DOMAIN].count_history
    station["liveStatus"]["operatingStatus"] = "in Betrieb"
    aioclient_mock.clear_requests()
    aioclient_mock.get(DETAIL_URL, json=station)
    await entry.runtime_data.async_refresh()
    notify.assert_awaited_once()
    assert hass.data[DOMAIN].alarm["status"] == "matched"
