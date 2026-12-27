"""Check operating status, scheduled access and other station details."""

import json
from pathlib import Path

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


def get_state(hass, key, domain="sensor"):
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"1-67141189_{key}"
    )
    return hass.states.get(entity_id)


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
