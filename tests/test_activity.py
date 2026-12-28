"""Exercise persistent one-shot alarms and the weekly signal."""

from dataclasses import replace
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import probatio
import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.setup import async_setup_component

from custom_components.dhl_packstation.activity import PackstationActivity
from custom_components.dhl_packstation.const import DOMAIN
from custom_components.dhl_packstation.history import record_sample, weekday_totals

from .conftest import DETAIL_URL, async_fire_time_changed
from .test_integration import entity_id, setup

STATION = "1-67141189"


def test_week_uses_two_dates_and_prunes_old_samples():
    now = datetime.fromisoformat("2026-11-23T11:00:00+01:00")
    today = now.date()
    days = {"2026-09-01": {"11": 99}}
    record_sample(days, now - timedelta(weeks=1), 0, today)
    assert weekday_totals(days, today)[0] == {"days": 1, "typical": None}
    record_sample(days, now, 8, today)
    record_sample(days, now + timedelta(minutes=15), 99, today)
    assert weekday_totals(days, today)[0] == {"days": 2, "typical": 4.0}
    assert weekday_totals(days, today)[6] == {"days": 0, "typical": None}
    assert "2026-09-01" not in days


async def test_waiting_alarm_ignores_stale_matches_and_persists(
    hass, entry, mock_dhl, station
):
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    station["geoPosition"] = {"latitude": 49.4, "longitude": 8.4}
    station["liveStatus"]["freeCompartmentsM"] = 1
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION, STATION],
            "s": 1,
            "m": 2,
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    notify.assert_not_called()
    total = hass.states.get(entity_id(hass, "free_total"))
    assert total.attributes["latitude"] == 49.4
    assert total.attributes["alarm"]["status"] == "waiting"
    assert "notifier" not in total.attributes["alarm"]

    stored = dict(hass.data[DOMAIN].alarm)
    stored.pop("allow_larger")
    stored.pop("require_access")
    await hass.data[DOMAIN].store.async_save({"history": {}, "alarm": stored})
    activity = PackstationActivity(hass)
    await activity.async_setup()
    assert activity.alarm_state["status"] == "waiting"
    station["liveStatus"]["freeCompartmentsM"] = 2
    station["liveStatus"]["sourceTimestamp"] = "2026-11-12T10:00:00Z"
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    entry.runtime_data.activity = activity
    await entry.runtime_data.async_refresh()
    notify.assert_not_called()

    station["liveStatus"]["sourceTimestamp"] = "2026-11-12T23:58:00Z"
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()
    notify.assert_awaited_once()
    assert "1× S · 2× M" in notify.call_args.args[0].data["message"]
    restored = PackstationActivity(hass)
    await restored.async_setup()
    await restored.async_observe(entry.runtime_data.data, entry.runtime_data.max_age)
    notify.assert_awaited_once()
    assert restored.alarm_state["match"] == STATION


@pytest.mark.parametrize("navigation", [["osm"], []])
async def test_alarm_immediate_inbox_and_cancel(
    hass, entry, mock_dhl, station, navigation
):
    station["geoPosition"] = {"latitude": 49.4, "longitude": 8.4}
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    assert await async_setup_component(hass, "persistent_notification", {})
    inbox = AsyncMock()
    hass.services.async_register("persistent_notification", "create", inbox)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": [STATION], "m": 2, "navigation": navigation},
        blocking=True,
    )
    assert hass.data[DOMAIN].alarm_state["status"] == "matched"
    inbox.assert_awaited_once()
    message = inbox.call_args.args[0].data["message"]
    assert ("[OpenStreetMap](" in message) == bool(navigation)
    assert "Apple Maps" not in message and "Google Maps" not in message
    await hass.services.async_call(
        DOMAIN, "start_alarm", {"stations": [STATION], "m": 99}, blocking=True
    )
    assert hass.data[DOMAIN].alarm_state["status"] == "waiting"
    with pytest.raises(HomeAssistantError, match="Stop the current"):
        await hass.services.async_call(
            DOMAIN, "start_alarm", {"stations": [STATION], "m": 99}, blocking=True
        )
    await hass.services.async_call(DOMAIN, "stop_alarm", blocking=True)
    assert hass.data[DOMAIN].alarm_state == {}


@pytest.mark.parametrize("navigation", [None, ["osm"], []])
async def test_alarm_waits_for_access_and_sends_route_for_larger_compartments(
    hass, entry, mock_dhl, station, freezer, navigation
):
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    station["geoPosition"] = {"latitude": 49.4, "longitude": 8.4}
    station["liveStatus"].update(
        freeCompartmentsS=0,
        freeCompartmentsM=2,
        freeCompartmentsL=1,
        freeCompartmentsXl=None,
    )
    station["pfTimeinfos"] = [
        {"type": "ACCESS_TIME", "weekday": 5, "timeFrom": "01:15", "timeTo": "21:00"}
    ]
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "s": 1,
            "m": 2,
            "notifier": "mobile_app_test",
            "allow_larger": True,
            "require_access": True,
            **({"navigation": navigation} if navigation is not None else {}),
        },
        blocking=True,
    )
    notify.assert_not_called()
    assert hass.states.get(entity_id(hass, "free_total")).state == "unavailable"
    source = hass.states.get(entity_id(hass, "source_timestamp"))
    assert source.attributes["alarm"]["status"] == "waiting"

    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert (
        restored.alarm_state["allow_larger"] and restored.alarm_state["require_access"]
    )
    entry.runtime_data.activity = restored
    freezer.move_to("2026-11-13T00:15:00+00:00")
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()

    notify.assert_awaited_once()
    payload = notify.call_args.args[0].data
    assert "2× M · 1× L" in payload["message"]
    assert "21:00" in payload["message"]
    routes = [
        "https://maps.apple.com/directions?destination=49.4%2C8.4",
        "https://www.google.com/maps/dir/?api=1&destination=49.4%2C8.4",
        "https://www.openstreetmap.org/directions?to=49.4%2C8.4#map=18/49.4/8.4",
    ]
    expected = routes[:2] if navigation is None else routes[-1:] if navigation else []
    assert [
        action["uri"] for action in payload.get("data", {}).get("actions", [])
    ] == expected


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"stations": [STATION]}, HomeAssistantError),
        ({"stations": [], "m": 1}, HomeAssistantError),
        ({"stations": ["1-27777172"], "m": 1}, HomeAssistantError),
        ({"stations": [STATION], "m": 1, "notifier": "irrelevant"}, HomeAssistantError),
        (
            {"stations": [STATION], "m": 1, "notifier": "mobile_app_missing"},
            HomeAssistantError,
        ),
        ({"stations": [STATION], "m": False}, probatio.Invalid),
        ({"stations": ["../wrong"], "m": 1}, probatio.Invalid),
    ],
)
async def test_reject_invalid_alarm(hass, entry, mock_dhl, data, error):
    await setup(hass, entry)
    with pytest.raises(error):
        await hass.services.async_call(DOMAIN, "start_alarm", data, blocking=True)


async def test_removing_station_clears_pending_alarm_and_history(hass, entry, mock_dhl):
    await setup(hass, entry)
    activity = hass.data[DOMAIN]
    assert STATION in activity.history
    await hass.services.async_call(
        DOMAIN, "start_alarm", {"stations": [STATION], "m": 99}, blocking=True
    )
    await hass.config_entries.async_remove(entry.entry_id)
    assert activity.alarm_state == {}
    assert STATION not in activity.history


async def test_notification_failure_keeps_request(hass, entry, mock_dhl):
    notify = AsyncMock(side_effect=HomeAssistantError("phone unavailable"))
    hass.services.async_register("notify", "mobile_app_test", notify)
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "s": 1,
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    assert hass.data[DOMAIN].alarm_state["status"] == "waiting"
    notify.side_effect = None
    await entry.runtime_data.async_refresh()
    assert hass.data[DOMAIN].alarm_state["status"] == "matched"


async def test_alarm_requires_admin(hass, entry, mock_dhl, hass_read_only_user):
    await setup(hass, entry)
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {"stations": [STATION], "s": 1},
            context=Context(user_id=hass_read_only_user.id),
            blocking=True,
        )


async def test_alarm_does_not_combine_stations(hass, entry, mock_dhl, station):
    from dataclasses import replace

    from .conftest import MockConfigEntry

    station["liveStatus"]["freeCompartmentsM"] = 1
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    other_id = "13-27777606"
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id=other_id,
        data={"postal_code": "27777", "station_number": "606", "primary_key": other_id},
    )
    other.add_to_hass(hass)
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION, other_id],
            "s": 1,
            "m": 2,
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    coordinator = entry.runtime_data
    sample = replace(
        coordinator.data,
        primary_key=other_id,
        compartments={"s": 0, "m": 2, "l": 0, "xl": 0},
    )
    await coordinator.activity.async_observe(sample, coordinator.max_age)
    notify.assert_not_called()
    ready = replace(sample, compartments={"s": 1, "m": 2, "l": None, "xl": None})
    await coordinator.activity.async_observe(ready, coordinator.max_age)
    notify.assert_awaited_once()
    assert coordinator.activity.alarm_state["match"] == other_id


@pytest.mark.parametrize(
    ("expires", "timestamp"),
    [
        ("1h", "2026-11-13T01:00:00+00:00"),
        ("4h", "2026-11-13T04:00:00+00:00"),
        ("today", "2026-11-13T23:00:00+00:00"),
        ("21:00", "2026-11-13T20:00:00+00:00"),
    ],
)
async def test_alarm_expires_without_a_station_refresh(
    hass, entry, mock_dhl, freezer, expires, timestamp
):
    """Expire a running search even when DHL sends no new data."""
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": [STATION], "m": 99, "expires": expires},
        blocking=True,
    )
    activity = hass.data[DOMAIN]
    assert activity.alarm_state["expires_at"] == timestamp
    deadline = datetime.fromisoformat(timestamp)
    freezer.move_to(deadline)
    async_fire_time_changed(hass, deadline)
    await hass.async_block_till_done()
    assert activity.alarm_state == {"status": "expired"}
    assert hass.states.get(entity_id(hass, "source_timestamp")).attributes["alarm"] == {
        "status": "expired"
    }
    await hass.services.async_call(
        DOMAIN, "start_alarm", {"stations": [STATION], "m": 99}, blocking=True
    )
    assert activity.alarm_state["status"] == "waiting"


async def test_restore_cannot_notify_after_deadline(hass, entry, mock_dhl, freezer):
    """Reject expired saved requests before matching a fresh update."""
    await setup(hass, entry)
    notify = AsyncMock()
    hass.services.async_register("notify", "mobile_app_test", notify)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "m": 99,
            "expires": "1h",
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    activity = hass.data[DOMAIN]
    await activity.store.async_save(
        {"history": {}, "alarm": {**activity.alarm, "sizes": {"m": 1}}}
    )
    freezer.move_to("2026-11-13T01:00:00+00:00")
    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert restored.alarm_state == {"status": "expired"}
    await hass.async_block_till_done()
    # The end of the search is reported, but never a match.
    assert [call.args[0].data["title"] for call in notify.call_args_list] == [
        "Package search ended"
    ]
    with pytest.raises(HomeAssistantError, match="remaining time"):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {"stations": [STATION], "m": 5, "expires": "01:00"},
            blocking=True,
        )


async def test_templates_are_private_persistent_and_editable(
    hass, entry, mock_dhl, hass_ws_client, hass_read_only_access_token
):
    """Store in the current user's scope without exposing presets in states."""
    ws = await hass_ws_client(hass)
    await setup(hass, entry)

    async def command(**msg):
        await ws.send_json_auto_id({"type": f"{DOMAIN}/alarm_templates", **msg})
        return await ws.receive_json()

    assert (await command())["result"] == []
    request = {"name": " Retouren ", "stations": [STATION], "m": 2, "expires": "4h"}
    reply = await command(save=request)
    expected = {
        "name": "Retouren",
        "notifier": "none",
        "expires": "4h",
        "sizes": {"s": 0, "m": 2, "l": 0, "xl": 0},
        "stations": [STATION],
        "allow_larger": False,
        "require_access": False,
    }
    assert reply["success"], reply
    assert reply["result"] == [expected]
    assert (
        "templates"
        not in hass.states.get(entity_id(hass, "source_timestamp")).attributes
    )
    hass.data[DOMAIN] = PackstationActivity(hass)
    await hass.data[DOMAIN].async_setup()
    assert (await command())["result"] == [expected]
    other = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    await other.send_json_auto_id({"type": f"{DOMAIN}/alarm_templates"})
    assert not (await other.receive_json())["success"]
    assert not (await command(save=request, delete="Retouren"))["success"]
    assert not (await command(save={**request, "name": "", "stations": []}))["success"]
    assert (await command(delete="Retouren"))["result"] == []


async def test_partial_size_history_is_restored_alongside_existing_totals(
    hass, entry, mock_dhl, freezer
):
    await setup(hass, entry)
    activity = hass.data[DOMAIN]
    runtime = entry.runtime_data
    station = runtime.data
    beginning = datetime.fromisoformat("2026-11-13T16:00:00+01:00")
    for weeks in range(3):
        when = beginning + timedelta(weeks=weeks)
        freezer.move_to(when)
        await activity.async_observe(
            replace(station, source_timestamp=when, compartments={"m": 0, "xl": 1}),
            runtime.max_age,
        )

    expected = {"m": {"4": []}, "xl": {"4": [{"start": 16, "percent": 100, "days": 3}]}}
    assert activity.availability_windows(STATION) == expected
    assert activity.week(STATION)[4]["days"] == 1
    await activity.store.async_save(activity._snapshot())
    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert restored.availability_windows(STATION) == expected
    assert restored.week(STATION) == activity.week(STATION)


async def test_named_alarms_match_independently_and_keep_their_recipients(
    hass, entry, mock_dhl, station, freezer
):
    """Match two searches in one observation and stop only the requested search."""
    calls = [AsyncMock(), AsyncMock()]
    for label, notify in zip(("abc", "xyz"), calls, strict=True):
        hass.services.async_register("notify", f"mobile_app_{label}", notify)
    station["geoPosition"] = {"latitude": 49.4, "longitude": 8.4}
    station["liveStatus"].update(freeCompartmentsM=0, freeCompartmentsXl=0)
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    for label, size, navigation in (("abc", "m", ["osm"]), ("xyz", "xl", [])):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {
                "stations": [STATION],
                size: 2,
                "alarm_id": label,
                "notifier": f"mobile_app_{label}",
                "title": f"Suche {label}",
                "navigation": navigation,
            },
            blocking=True,
        )
    activity = hass.data[DOMAIN]
    assert activity.alarm_state == {}
    assert {alarm["id"] for alarm in activity.admin_alarm_states} == {"abc", "xyz"}
    with pytest.raises(HomeAssistantError, match="Stop the current"):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {"stations": [STATION], "m": 10, "alarm_id": "abc"},
            blocking=True,
        )
    await hass.services.async_call(DOMAIN, "stop_alarm", blocking=True)
    assert len(activity.alarms) == 2

    station["liveStatus"].update(freeCompartmentsM=2, freeCompartmentsXl=2)
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    freezer.tick(timedelta(minutes=2))
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()
    for notify, size in zip(calls, ("M", "XL"), strict=True):
        notify.assert_awaited_once()
        assert f"2× {size}" in notify.call_args.args[0].data["message"]
        assert "Suche " in notify.call_args.args[0].data["title"]
    assert (
        calls[0].call_args.args[0].data["data"]["actions"][0]["title"]
        == "OpenStreetMap"
    )
    assert "data" not in calls[1].call_args.args[0].data
    assert {alarm["status"] for alarm in activity.admin_alarm_states} == {"matched"}
    await hass.services.async_call(
        DOMAIN, "stop_alarm", {"alarm_id": "abc"}, blocking=True
    )
    assert set(activity.alarms) == {"xyz"}


async def test_parallel_expiry_restores_and_leaves_other_search_waiting(
    hass, entry, mock_dhl, freezer
):
    await setup(hass, entry)
    for identifier, expires in (("fast", "1h"), ("long", "4h"), ("default", "")):
        await hass.services.async_call(
            DOMAIN,
            "start_alarm",
            {
                "stations": [STATION],
                "m": 99,
                "alarm_id": identifier,
                "expires": expires,
            },
            blocking=True,
        )
    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert set(restored.alarms) == {"default", "fast", "long"}
    assert restored.alarm_state["status"] == "waiting"
    one_hour = datetime.fromisoformat("2026-11-13T01:00:00+00:00")
    freezer.move_to(one_hour)
    async_fire_time_changed(hass, one_hour)
    await hass.async_block_till_done()
    assert restored.alarms["fast"]["status"] == "expired"
    assert restored.alarms["long"]["status"] == "waiting"
    assert restored.alarm_state["status"] == "waiting"
    await restored.async_remove_station(STATION)
    assert list(restored.alarms) == ["fast"]


async def test_alarm_subscription_exposes_recipients_only_to_admin(
    hass, entry, mock_dhl, hass_ws_client, hass_read_only_access_token
):
    ws = await hass_ws_client(hass)
    await setup(hass, entry)
    hass.services.async_register("notify", "mobile_app_test", AsyncMock())
    await ws.send_json_auto_id({"type": f"{DOMAIN}/subscribe_alarms"})
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"] == []
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {
            "stations": [STATION],
            "m": 99,
            "alarm_id": "new-1",
            "notifier": "mobile_app_test",
        },
        blocking=True,
    )
    (alarm,) = (await ws.receive_json())["event"]
    assert alarm["id"] == "new-1"
    assert alarm["notifier"] == "mobile_app_test"
    assert (
        hass.states.get(entity_id(hass, "source_timestamp")).attributes["alarm"] == {}
    )
    readonly = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    await readonly.send_json_auto_id({"type": f"{DOMAIN}/subscribe_alarms"})
    assert not (await readonly.receive_json())["success"]


async def test_notification_transport_failure_preserves_fresh_counts_and_retries(
    hass, entry, mock_dhl, station
):
    """Report the latest occupancy even if the notification service fails."""
    notifier = AsyncMock(side_effect=[OSError("test delivery unavailable"), None])
    hass.services.async_register("notify", "mobile_app_test", notifier)
    station["liveStatus"]["freeCompartmentsM"] = 0
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    await setup(hass, entry)
    await hass.services.async_call(
        DOMAIN,
        "start_alarm",
        {"stations": [STATION], "m": 2, "notifier": "mobile_app_test"},
        blocking=True,
    )

    station["liveStatus"]["freeCompartmentsM"] = 4
    mock_dhl.clear_requests()
    mock_dhl.get(DETAIL_URL, json=station)
    runtime = entry.runtime_data
    await runtime.async_refresh()
    assert runtime.last_update_success
    assert hass.states.get(entity_id(hass, "free_m")).state == "4"
    assert hass.data[DOMAIN].alarm["status"] == "waiting"

    await runtime.async_refresh()
    assert notifier.await_count == 2
    assert hass.data[DOMAIN].alarm["status"] == "matched"
    await runtime.async_refresh()
    assert notifier.await_count == 2
