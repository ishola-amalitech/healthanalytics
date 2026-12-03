"""Check the planner's reference window, missing days, and capacity comparison."""

from datetime import date, timedelta
from unittest import TestCase

from demand_planner import (
    reference_demand,
    reference_period,
    replay_month,
    review_months,
    weekday_demand,
)


class DemandPlannerTests(TestCase):
    def test_review_month_needs_reference_history_and_a_month_end(self) -> None:
        first = date(2025, 1, 1)
        observed = {first + timedelta(days=day) for day in range(150)}
        self.assertEqual(review_months(observed), [date(2025, 4, 1)])
        start, end = reference_period(date(2025, 4, 12))
        self.assertEqual(start, date(2025, 1, 6))
        self.assertEqual(end, date(2025, 3, 31))

    def test_weekday_percentile_counts_observed_days_with_zero_selected_visits(self) -> None:
        month = date(2025, 4, 1)
        start, _ = reference_period(month)
        mondays = [start + timedelta(weeks=week) for week in range(11)]
        samples = reference_demand(month, set(mondays), {mondays[-1]: 25, mondays[-2]: 10})
        monday, tuesday, *_ = weekday_demand(samples)
        self.assertEqual(
            (monday.sample_days, monday.median_visits, monday.high_visits), (11, 0, 10)
        )
        self.assertEqual(
            (tuesday.sample_days, tuesday.median_visits, tuesday.high_visits), (0, None, None)
        )

    def test_replay_keeps_unknown_days_and_flags_only_hidden_overages(self) -> None:
        month = date(2025, 4, 1)
        second, third = month + timedelta(days=1), month + timedelta(days=2)
        replay = replay_month(month, {month, second, third}, {month: 10, second: 5}, [5] * 7)
        self.assertEqual(replay.average_visits, 5)
        self.assertEqual(replay.days[0].visits_above_capacity, 5)
        self.assertTrue(replay.days[0].hidden_by_average)
        self.assertEqual(replay.days[1].visits_above_capacity, 0)
        self.assertFalse(replay.days[1].hidden_by_average)
        self.assertEqual(replay.days[2].visits, 0)
        self.assertIsNone(replay.days[3].visits)
        self.assertIsNone(replay.days[3].visits_above_capacity)

    def test_capacity_overrides_follow_the_calendar_day(self) -> None:
        month = date(2025, 4, 1)  # Tuesday
        saturday = date(2025, 4, 5)
        limits = [10, 10, 10, 10, 10, 2, 3]
        replay = replay_month(month, {month, saturday}, {month: 4, saturday: 4}, limits)
        self.assertEqual(replay.days[0].capacity, 10)
        self.assertEqual(replay.days[4].capacity, 2)
        self.assertEqual(replay.days[4].visits_above_capacity, 2)
        self.assertFalse(replay.days[4].hidden_by_average)
