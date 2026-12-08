"""Check how local measurements become typical weekly time windows."""

from datetime import datetime, timedelta

from custom_components.dhl_packstation.history import record_size_sample, size_windows
from custom_components.dhl_packstation.trip import STATION_TIMEZONE


def test_each_observed_date_has_the_same_weight_and_unknown_is_not_zero():
    today = datetime(2026, 12, 8, 17, tzinfo=STATION_TIMEZONE)
    days = {}
    cutoff = today - timedelta(days=56)
    record_size_sample(days, cutoff, {"xl": 1}, cutoff.date())
    for weeks, xl in enumerate([2, 1, 0]):
        when = today - timedelta(weeks=weeks)
        assert record_size_sample(days, when, {"xl": xl, "m": None}, today.date())
        assert not record_size_sample(days, when, {"xl": 1}, today.date())
    assert record_size_sample(days, today.replace(hour=16), {"xl": 1}, today.date())
    assert record_size_sample(days, today, {"m": 0}, today.date())
    assert (
        record_size_sample(days, today + timedelta(days=1), {"xl": 2}, today.date())
        is False
    )
    assert record_size_sample(days, today, {"s": None}, today.date()) is False
    assert cutoff.date().isoformat() not in days
    assert size_windows(days, today.date()) == {
        "xl": {"1": [{"start": 16, "percent": 67, "days": 3}]}
    }


def test_three_unavailable_dates_are_distinct_from_insufficient_observations():
    today = datetime(2026, 12, 8, 23, tzinfo=STATION_TIMEZONE)
    days = {}
    for weeks in range(3):
        when = today - timedelta(weeks=weeks)
        record_size_sample(days, when, {"xl": 0}, today.date())
        record_size_sample(days, when.replace(hour=13), {"s": 2}, today.date())
    assert size_windows(days, today.date()) == {
        "xl": {"1": []},
        "s": {"1": [{"start": 12, "percent": 100, "days": 3}]},
    }
