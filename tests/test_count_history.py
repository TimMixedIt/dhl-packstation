"""Verify simultaneous package history and equally weighted weekly windows."""

from datetime import datetime, timedelta

from custom_components.dhl_packstation.history import (
    package_history_summary,
    record_count_sample,
)
from custom_components.dhl_packstation.trip import STATION_TIMEZONE


def test_complete_counts_are_recorded_once_per_hour_and_expire():
    now = datetime(2026, 12, 8, 17, tzinfo=STATION_TIMEZONE)
    history = {}
    counts = {"s": 2, "m": 0, "l": 1, "xl": 0}
    old = now - timedelta(days=56)
    assert record_count_sample(history, old, counts, old.date())
    assert record_count_sample(history, now, {**counts, "m": None}, now.date())
    assert old.date().isoformat() not in history
    assert not record_count_sample(history, now, {**counts, "m": None}, now.date())
    assert record_count_sample(history, now, counts, now.date())
    assert not record_count_sample(history, now, {**counts, "m": 5}, now.date())
    assert history[now.date().isoformat()]["17"] == [2, 0, 1, 0]
    assert not record_count_sample(history, now + timedelta(days=1), counts, now.date())


def test_windows_preserve_joint_counts_and_weight_each_date_equally():
    now = datetime(2026, 12, 8, 17, tzinfo=STATION_TIMEZONE)
    history = {}
    for week in range(3):
        day = now - timedelta(weeks=week)
        record_count_sample(history, day, {"s": 1, "m": 2, "l": 0, "xl": 0}, now.date())
    record_count_sample(
        history, now.replace(hour=16), {"s": 0, "m": 0, "l": 3, "xl": 0}, now.date()
    )
    assert package_history_summary(history, now.date()) == [
        {
            "weekday": 1,
            "start": 16,
            "days": 3,
            "samples": [[0, 0, 3, 0, 0.5], [1, 2, 0, 0, 2.5]],
        }
    ]
    assert package_history_summary(history, now.date() + timedelta(days=57)) == []


def test_insufficient_dates_do_not_produce_a_forecast():
    now = datetime(2026, 12, 8, 17, tzinfo=STATION_TIMEZONE)
    history = {}
    for week in range(2):
        record_count_sample(
            history,
            now - timedelta(weeks=week),
            {"s": 0, "m": 0, "l": 0, "xl": 0},
            now.date(),
        )
    assert package_history_summary(history, now.date()) == []
