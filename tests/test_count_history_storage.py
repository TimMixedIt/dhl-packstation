"""Verify count history across Home Assistant storage and stale observations."""

from dataclasses import replace
from datetime import datetime, timedelta

from custom_components.dhl_packstation.activity import PackstationActivity
from custom_components.dhl_packstation.const import DOMAIN

from .test_integration import setup


async def test_count_history_restores_without_converting_legacy_booleans(
    hass, entry, mock_dhl, freezer
):
    await setup(hass, entry)
    activity = hass.data[DOMAIN]
    runtime = entry.runtime_data
    station = runtime.data
    beginning = datetime.fromisoformat("2026-11-13T16:00:00+01:00")
    activity.size_history[station.primary_key] = {
        (beginning + timedelta(weeks=week)).date().isoformat(): {"16": {"m": True}}
        for week in range(3)
    }
    assert activity.package_availability_history(station.primary_key) == []
    for week in range(3):
        when = beginning + timedelta(weeks=week)
        freezer.move_to(when)
        await activity.async_observe(
            replace(
                station,
                source_timestamp=when,
                compartments={"s": 1, "m": week, "l": 0, "xl": 0},
            ),
            runtime.max_age,
        )
    expected = activity.package_availability_history(station.primary_key)
    assert expected == [
        {
            "weekday": 4,
            "start": 16,
            "days": 3,
            "samples": [[1, 0, 0, 0, 1.0], [1, 1, 0, 0, 1.0], [1, 2, 0, 0, 1.0]],
        }
    ]
    await activity.async_observe(
        replace(station, source_timestamp=when - timedelta(hours=4)), runtime.max_age
    )
    assert activity.package_availability_history(station.primary_key) == expected
    await activity.store.async_save(activity._snapshot())
    restored = PackstationActivity(hass)
    await restored.async_setup()
    assert restored.package_availability_history(station.primary_key) == expected
    await restored.async_remove_station(station.primary_key)
    assert restored.package_availability_history(station.primary_key) == []
