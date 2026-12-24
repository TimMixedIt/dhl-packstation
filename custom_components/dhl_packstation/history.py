"""Summarize actual fresh observations by local weekday."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import mean, median

from .const import COMPARTMENTS

HISTORY_DAYS = 56
MIN_WINDOW_DAYS = 3

type SizeHistory = dict[str, dict[str, dict[str, bool]]]
type CountHistory = dict[str, dict[str, list[int]]]


def record_sample(
    days: dict[str, dict[str, int]],
    timestamp: datetime,
    total: int,
    today: date,
) -> None:
    """Retain one observation per local hour over the last eight weeks."""
    cutoff = (today - timedelta(days=HISTORY_DAYS - 1)).isoformat()
    for day in list(days):
        if day < cutoff:
            del days[day]
    if timestamp.date().isoformat() >= cutoff:
        samples = days.setdefault(timestamp.date().isoformat(), {})
        samples.setdefault(str(timestamp.hour), total)


def weekday_totals(days: dict[str, dict[str, int]], today: date) -> list[dict]:
    """Use equally weighted daily medians and require two dates per weekday."""
    cutoff = today - timedelta(days=HISTORY_DAYS - 1)
    by_weekday = defaultdict(list)
    for key, hours in days.items():
        day = date.fromisoformat(key)
        if cutoff <= day <= today and hours:
            by_weekday[day.weekday()].append(median(hours.values()))
    return [
        {
            "days": len(values := by_weekday[weekday]),
            "typical": median(values) if len(values) >= 2 else None,
        }
        for weekday in range(7)
    ]


def record_size_sample(
    days: SizeHistory,
    timestamp: datetime,
    counts: dict[str, int | None],
    today: date,
) -> bool:
    """Keep the first known availability per size and local hour."""
    cutoff = (today - timedelta(days=HISTORY_DAYS - 1)).isoformat()
    expired = [day for day in days if day < cutoff]
    for day in expired:
        del days[day]
    key = timestamp.date().isoformat()
    if not cutoff <= key <= today.isoformat():
        return bool(expired)
    known = {size: count > 0 for size, count in counts.items() if count is not None}
    if not known:
        return bool(expired)
    hour = days.setdefault(key, {}).setdefault(str(timestamp.hour), {})
    additions = {
        size: has_space for size, has_space in known.items() if size not in hour
    }
    hour.update(additions)
    return bool(expired or additions)


def size_windows(days: SizeHistory, today: date) -> dict:
    """Rank two-hour windows using equally weighted dates, not polling frequency."""
    cutoff = today - timedelta(days=HISTORY_DAYS - 1)
    rates: dict[tuple[str, int, int], list[float]] = defaultdict(list)
    for key, hours in days.items():
        day = date.fromisoformat(key)
        if not cutoff <= day <= today:
            continue
        by_day: dict[tuple[str, int], list[bool]] = defaultdict(list)
        for hour, sample in hours.items():
            start = int(hour) // 2 * 2
            for size, free in sample.items():
                by_day[size, start].append(free)
        for (size, start), samples in by_day.items():
            rates[size, day.weekday(), start].append(mean(samples))

    by_size: dict[str, dict[str, list[dict]]] = {}
    for (size, weekday, start), daily in rates.items():
        if len(daily) < MIN_WINDOW_DAYS:
            continue
        windows = by_size.setdefault(size, {}).setdefault(str(weekday), [])
        average = mean(daily)
        if average >= 2 / 3:
            windows.append(
                {"start": start, "percent": round(average * 100), "days": len(daily)}
            )
    for weekdays in by_size.values():
        for key, windows in weekdays.items():
            weekdays[key] = sorted(
                windows, key=lambda row: (-row["percent"], row["start"])
            )[:3]
    return by_size


def record_count_sample(
    days: CountHistory,
    timestamp: datetime,
    counts: dict[str, int | None],
    today: date,
) -> bool:
    """Keep the first complete, simultaneous count snapshot per local hour."""
    cutoff = (today - timedelta(days=HISTORY_DAYS - 1)).isoformat()
    expired = [day for day in days if day < cutoff]
    for day in expired:
        del days[day]
    key = timestamp.date().isoformat()
    if not cutoff <= key <= today.isoformat():
        return bool(expired)
    values = [counts.get(size) for size in COMPARTMENTS]
    if any(value is None or value < 0 for value in values):
        return bool(expired)
    hours = days.setdefault(key, {})
    hour = str(timestamp.hour)
    if hour in hours:
        return bool(expired)
    hours[hour] = [value for value in values if value is not None]
    return True


def package_history_summary(days: CountHistory, today: date) -> list[dict]:
    """Summarize simultaneous counts with equal weight for each observed date.

    Each sample contains S, M, L, XL and its weight. A date contributes a
    total weight of one per two-hour window, even if an hour was missed.
    """
    cutoff = today - timedelta(days=HISTORY_DAYS - 1)
    windows: dict[tuple[int, int], dict[date, list[tuple[int, ...]]]] = {}
    for key, hours in days.items():
        day = date.fromisoformat(key)
        if not cutoff <= day <= today:
            continue
        for hour, counts in hours.items():
            start = int(hour) // 2 * 2
            dates = windows.setdefault((day.weekday(), start), {})
            dates.setdefault(day, []).append(tuple(counts))

    summary = []
    for (weekday, start), dates in sorted(windows.items()):
        if len(dates) < MIN_WINDOW_DAYS:
            continue
        weights: dict[tuple[int, ...], float] = defaultdict(float)
        for samples in dates.values():
            for counts in samples:
                weights[counts] += 1 / len(samples)
        summary.append(
            {
                "weekday": weekday,
                "start": start,
                "days": len(dates),
                "samples": [
                    [*counts, weight] for counts, weight in sorted(weights.items())
                ],
            }
        )
    return summary
