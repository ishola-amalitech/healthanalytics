# Specialty Demand Planner

## How it changes the planning discussion

A monthly activity total tells an operations manager how busy a specialty
was overall. The planner shows which days exceeded a proposed workload
limit. A manager can enter the intended visits per day, vary the limit by
day of the week, and review the dates that would have required extra
capacity or rescheduling under that scenario.

Open **Demand planner** in the Streamlit review app. Select a specialty,
visit type, and historical month. **Weekday profile** shows typical and
busy-day volumes from the preceding 12 full calendar weeks. **Month replay**
compares the selected month's observed visits with the proposed limit for
each date. Both views can be downloaded as aggregate CSVs.

## Demonstrated operational value

The example uses outpatient Cardiology in August 2026 from the published
`lab-extract-v1` batch. The prior reference window ran from 4 May through
26 July 2026 and included all 84 days. The initial limit of eight is the
rounded-up average from that reference period. Both limits below are
planning scenarios.

| August 2026 measure | 8 visits per day | 10 visits per day |
|---|---:|---:|
| Recorded visits across 31 observed days | 229 | 229 |
| Average recorded visits per day | 7.39 | 7.39 |
| Peak recorded visits in one day | 13 | 13 |
| Days above the proposed limit | 11 | 4 |
| Visits above the limit, summed across those days | 24 | 7 |
| Above-limit days the monthly average would have hidden | 11 | 4 |

A monthly-average check would have shown **7.39 visits against a limit of
eight**. The replay identified **11 dates** for an operations manager to
review. For example, 6 August recorded 13 visits, five above that limit.
Raising the scenario to ten gives the team a way to compare seven fewer
above-limit days against the cost of planning 62 extra slots across the
month. The extract provides no staffing or appointment cost data.

The counts were verified with a separate PostgreSQL rollup at encounter
grain and with the app's interactive controls. Changing Thursdays alone
from eight to ten left the other days' limits at eight and reduced the
simulated above-limit counts to 10 days and 18 visits.

## Counting and coverage

- Count one visit per encounter on its admission date, using the recorded
  encounter specialty and the selected visit type. The app reads the
  latest published reporting batch and uses aggregate data.
- Build the weekday profile from the 12 complete Monday–Sunday weeks
  before the replay month begins. The median describes a typical day.
  The 90th percentile is the nearest-rank observed count at or above
  90% of the ordered sample. The planner displays the number of observed
  days for each weekday.
- If the network recorded visits on a date and the chosen group has
  none, count zero for that group. A date with no recorded activity
  anywhere in the network has unknown coverage. Leave its volume blank
  and exclude it from demand statistics and above-limit counts.
- A day is hidden by the monthly average when its observed volume exceeds
  that day's limit and the month's average across observed dates fits
  within the same limit.
- Observed volume describes recorded service use. Appointment availability,
  staffing, bed occupancy, and unmet demand require other data.

[Daily demand SQL](../scripts/reporting/queries/specialty_demand_by_day.sql) · [Planner calculations](../demand_planner.py) · [Run the review app](../README.md#open-the-streamlit-review-app)
