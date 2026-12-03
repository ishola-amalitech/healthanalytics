"""Historical weekday demand and capacity replay at the encounter-count grain."""

from calendar import monthrange
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil
from statistics import mean, median

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
REFERENCE_WEEKS = 12


@dataclass(frozen=True)
class WeekdayDemand:
    weekday: str
    sample_days: int
    median_visits: float | None
    high_visits: int | None


@dataclass(frozen=True)
class DemandDay:
    date: date
    visits: int | None
    capacity: int
    visits_above_capacity: int | None
    hidden_by_average: bool


@dataclass(frozen=True)
class MonthReplay:
    days: tuple[DemandDay, ...]
    average_visits: float | None


def month_days(month: date) -> list[date]:
    return [
        date(month.year, month.month, day)
        for day in range(1, monthrange(month.year, month.month)[1] + 1)
    ]


def reference_period(month: date) -> tuple[date, date]:
    """Return the start and exclusive end of the 12 full weeks before a month."""
    month = month.replace(day=1)
    end = month - timedelta(days=month.weekday())
    return end - timedelta(weeks=REFERENCE_WEEKS), end


def review_months(network_days: AbstractSet[date]) -> list[date]:
    if not network_days:
        return []
    earliest, latest = min(network_days), max(network_days)
    month = earliest.replace(day=1)
    available: list[date] = []
    # Only offer months inside the observed date bounds with a complete
    # preceding calendar reference window. Gaps inside either remain visible.
    while month <= latest:
        days = month_days(month)
        end_of_month = days[-1]
        if (
            reference_period(month)[0] >= earliest
            and end_of_month <= latest
            and any(day in network_days for day in days)
        ):
            available.append(month)
        month = end_of_month + timedelta(days=1)
    return available[::-1]


def reference_demand(
    month: date,
    network_days: AbstractSet[date],
    visits: Mapping[date, int],
) -> list[tuple[date, int]]:
    start, end = reference_period(month)
    # On a network-observed day, absence of the selected group means zero
    # visits in that group. A date absent network-wide has unknown coverage.
    return [(day, visits.get(day, 0)) for day in sorted(network_days) if start <= day < end]


def weekday_demand(samples: Sequence[tuple[date, int]]) -> list[WeekdayDemand]:
    profile: list[WeekdayDemand] = []
    for index, weekday in enumerate(WEEKDAYS):
        counts = sorted(visits for day, visits in samples if day.weekday() == index)
        # Use the nearest-rank 90th percentile, an observed whole visit count.
        p90 = counts[ceil(0.9 * len(counts)) - 1] if counts else None
        profile.append(WeekdayDemand(weekday, len(counts), median(counts) if counts else None, p90))
    return profile


def replay_month(
    month: date,
    network_days: AbstractSet[date],
    visits: Mapping[date, int],
    capacity_by_weekday: Sequence[int],
) -> MonthReplay:
    days = month_days(month)
    daily_visits = [visits.get(day, 0) for day in days if day in network_days]
    average = mean(daily_visits) if daily_visits else None
    replay: list[DemandDay] = []
    for day in days:
        capacity = capacity_by_weekday[day.weekday()]
        actual = visits.get(day, 0) if day in network_days else None
        excess = max(actual - capacity, 0) if actual is not None else None
        # The monthly average would have looked manageable for this day's
        # limit even though the recorded volume exceeded it.
        hidden = bool(excess) and average is not None and average <= capacity
        replay.append(DemandDay(day, actual, capacity, excess, hidden))
    return MonthReplay(tuple(replay), average)
