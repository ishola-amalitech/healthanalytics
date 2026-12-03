"""Local, read-only review dashboard for the HealthTech Analytics lab."""

import json
import os
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from html import escape
from math import ceil
from pathlib import Path
from statistics import mean
from typing import LiteralString, TypedDict, cast

import altair as alt
import pandas as pd
import psycopg
import streamlit as st
from dotenv import load_dotenv
from psycopg.rows import dict_row

from demand_planner import (
    REFERENCE_WEEKS,
    WEEKDAYS,
    reference_demand,
    reference_period,
    replay_month,
    review_months,
    weekday_demand,
)

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
DIAGRAMS = ROOT / "diagrams"
REPORT_DIR = ROOT / "scripts" / "reporting" / "queries"
REPORTS = {
    "01_monthly_specialty_activity": "Specialty activity",
    "02_diagnosis_procedure_combinations": "Diagnosis–procedure pairs",
    "03_thirty_day_readmissions": "Thirty-day readmissions",
    "04_monthly_specialty_revenue": "Specialty revenue",
}
ACTIVITY, PAIRS, READMISSIONS, REVENUE = REPORTS
DEMAND = "specialty_demand_by_day"
LAYERS = ["Clinical baseline", "Reporting layer"]
COLORS = ["#526b83", "#087c71"]
LATEST_BATCH = """
SELECT refresh_number, batch_id, snapshot_date, published_at,
       readmission_cutoff, reporting_counts, quality_counts
FROM reporting.refresh_batch
ORDER BY refresh_number DESC
LIMIT 1
"""

load_dotenv(ROOT / ".env")


class PublicationChanged(RuntimeError):
    """The report transaction opened after a newer batch was published."""


class QualityCounts(TypedDict):
    unmatched_bills: int
    unresolved_patient_encounters: int
    unknown_provider_assignments: int


class PublishedBatch(TypedDict):
    refresh_number: int
    batch_id: str
    snapshot_date: date | None
    published_at: datetime
    readmission_cutoff: date | None
    reporting_counts: dict[str, int]
    quality_counts: QualityCounts


class DemandObservation(TypedDict):
    admission_date: date
    specialty_id: int | float
    specialty: str | None
    visit_type: str
    encounter_count: int


def local_database() -> psycopg.Connection[tuple[object, ...]]:
    # The app uses the Compose loopback port and the same local .env. Fixed
    # SQL files are the only report inputs. UI filters act on aggregate rows.
    return psycopg.connect(
        host="127.0.0.1",
        port=os.getenv("POSTGRES_PORT", "5432"),
        dbname=os.getenv("POSTGRES_DB", "healthanalytics"),
        user=os.getenv("POSTGRES_USER", "healthanalytics"),
        password=os.getenv("POSTGRES_PASSWORD"),
        connect_timeout=3,
        options="-c timezone=UTC -c statement_timeout=15000",
    )


def current_batch() -> PublishedBatch | None:
    with local_database() as connection:
        connection.read_only = True
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(LATEST_BATCH)
            return cast(PublishedBatch | None, cursor.fetchone())


@st.cache_data(ttl=300, show_spinner=False)
def report_rows(
    report: str, refresh_number: int, batch_id: str, published_at: datetime
) -> pd.DataFrame:
    # Check the publication and run the report in the same database snapshot.
    # Cache keys include the publication, so a newly committed batch loads
    # fresh results even if the preceding cache entry has not expired.
    if report not in REPORTS and report != DEMAND:
        raise ValueError("Unknown report")
    with local_database() as connection:
        connection.read_only = True
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with connection.cursor() as cursor:
            cursor.execute(LATEST_BATCH)
            row = cursor.fetchone()
            if row is None or (row[0], row[1], row[3]) != (refresh_number, batch_id, published_at):
                raise PublicationChanged
            # The report name was checked against the fixed, checked-in query list.
            statement = cast(
                LiteralString, (REPORT_DIR / f"{report}.sql").read_text(encoding="utf-8")
            )
            cursor.execute(statement)
            description = cursor.description
            if description is None:
                raise RuntimeError(f"{report} returned no columns")
            return pd.DataFrame.from_records(
                cursor.fetchall(), columns=[field.name for field in description]
            )


def live_report(report: str, batch: PublishedBatch) -> pd.DataFrame:
    return report_rows(report, batch["refresh_number"], batch["batch_id"], batch["published_at"])


def date_label(value: date | None) -> str:
    return value.isoformat() if value is not None else "Unknown"


def page_header(
    title: str, subtitle: str | None = None, *, batch: PublishedBatch | None = None
) -> None:
    description = f"<p>{escape(subtitle)}</p>" if subtitle else ""
    publication = ""
    if batch is not None:
        published = batch["published_at"].astimezone(UTC)
        label = f"{published:%d %b %Y, %H:%M UTC}"
        publication = (
            '<div class="review-publication">'
            '<span class="review-publication-label">Published batch</span>'
            f"<code>{escape(batch['batch_id'])}</code>"
            f'<time datetime="{published.isoformat()}">{label}</time>'
            "</div>"
        )
    st.html(
        '<header class="review-hero">'
        f"<div><h1>{escape(title)}</h1>{description}</div>{publication}</header>"
    )


def show_chart(chart: alt.Chart | alt.LayerChart | alt.FacetChart) -> None:
    # Altair's generated configure signature leaves its extra keyword arguments untyped.
    chart = chart.configure(  # pyright: ignore[reportUnknownMemberType]
        background="transparent",
        view={"stroke": None},
        axis={
            "labelColor": "#465e70",
            "titleColor": "#233d4f",
            "gridColor": "#dbe6ec",
            "tickColor": "#c1d1dc",
            "domainColor": "#c1d1dc",
            "labelFontSize": 13,
            "titleFontSize": 14,
        },
        legend={"labelColor": "#465e70", "labelFontSize": 13, "titleColor": "#233d4f"},
    )
    st.altair_chart(chart, width="stretch")


def display_table(frame: pd.DataFrame, file_name: str) -> None:
    # Streamlit also accepts a PyArrow type with incomplete annotations.
    st.dataframe(frame, hide_index=True, width="stretch")  # pyright: ignore[reportUnknownMemberType]
    st.download_button(
        "Download CSV",
        frame.to_csv(index=False).encode("utf-8"),
        file_name=file_name,
        mime="text/csv",
    )


def filter_by_specialty_and_year(frame: pd.DataFrame, date_column: str) -> pd.DataFrame:
    subset = frame.copy()
    subset[date_column] = pd.to_datetime(subset[date_column])
    years = sorted(subset[date_column].dt.year.dropna().astype(int).unique(), reverse=True)
    options = sorted(subset["specialty"].dropna().unique())
    first, second = st.columns(2)
    specialty = first.selectbox(
        "Specialty", ["All specialties", *options], key=f"{date_column}_specialty"
    )
    year = second.selectbox("Year", ["All years", *years], key=f"{date_column}_year")
    if specialty != "All specialties":
        subset = subset[subset["specialty"] == specialty]
    if year != "All years":
        matches_year = cast("pd.Series[bool]", subset[date_column].dt.year.eq(year))
        subset = subset.loc[matches_year]
    return subset


def encounter_chart(frame: pd.DataFrame) -> None:
    monthly = (
        frame.dropna(subset=["admission_month"])
        .groupby(["admission_month", "visit_type"], as_index=False)["encounter_count"]
        .sum()
    )
    if monthly.empty:
        return
    palette = {
        "outpatient": "#087c71",
        "inpatient": "#486eab",
        "emergency": "#a65733",
        "Unknown visit type": "#64748b",
    }
    types = [visit_type for visit_type in palette if visit_type in monthly["visit_type"].unique()]
    chart = (
        alt.Chart(monthly)
        .mark_line(point=True, strokeWidth=2.5)
        .encode(
            x=alt.X("admission_month:T", title="Admission month", axis=alt.Axis(format="%b %Y")),
            y=alt.Y("encounter_count:Q", title="Encounters"),
            color=alt.Color(
                "visit_type:N",
                title="Visit type",
                scale=alt.Scale(domain=types, range=[palette[visit_type] for visit_type in types]),
                legend=alt.Legend(orient="top", columns=3),
            ),
            tooltip=[
                alt.Tooltip("admission_month:T", title="Month", format="%b %Y"),
                alt.Tooltip("visit_type:N", title="Visit type"),
                alt.Tooltip("encounter_count:Q", title="Encounters", format=","),
            ],
        )
        .properties(height=280)
    )
    show_chart(chart)


def overview(batch: PublishedBatch) -> None:
    page_header("HealthTech Analytics", "Clinical reporting overview", batch=batch)
    counts = batch["reporting_counts"]
    quality = batch["quality_counts"]
    eligible = counts["readmission_eligible"]
    rate = f"{100 * counts['readmitted_day_1_to_30'] / eligible:.2f}%" if eligible else "—"
    with st.container(key="overview_metrics"):
        for card, label, value in zip(
            st.columns(4),
            ("Encounters", "Bills", "Pair occurrences", "30-day readmission rate"),
            (f"{counts['encounters']:,}", f"{counts['billing']:,}", f"{counts['pairs']:,}", rate),
            strict=True,
        ):
            card.metric(label, value, border=True)

    with st.container(key="overview_panels"):
        main, side = st.columns([2.55, 1])
        with main, st.container(border=True, key="encounter_trend"):
            st.subheader("Monthly encounters")
            activity = live_report(ACTIVITY, batch)
            activity["admission_month"] = pd.to_datetime(activity["admission_month"])
            encounter_chart(activity)
        with side, st.container(border=True, key="quality_checks"):
            st.subheader("Data quality")
            checks = (
                ("Bills with no matched encounter", quality["unmatched_bills"]),
                ("Encounters with no matched patient", quality["unresolved_patient_encounters"]),
                (
                    "Encounters with unknown provider assignment",
                    quality["unknown_provider_assignments"],
                ),
            )
            st.html(
                '<dl class="review-quality">'
                + "".join(
                    f"<div><dt>{label}</dt><dd>{count:,}</dd></div>" for label, count in checks
                )
                + "</dl>"
            )
            st.caption(f"Readmission cutoff · {date_label(batch['readmission_cutoff'])}")
            st.caption(f"Source snapshot date · {date_label(batch['snapshot_date'])}")


def specialty_activity(frame: pd.DataFrame) -> None:
    selected = filter_by_specialty_and_year(frame, "admission_month")
    visits = sorted(
        selected["visit_type"].dropna().unique(),
        key=lambda visit: (visit == "Unknown visit type", visit),
    )
    types = st.multiselect("Visit type", visits, default=visits)
    selected = selected[selected["visit_type"].isin(types)]
    if selected.empty:
        st.info("No activity matches these filters.")
    encounter_chart(selected)
    st.caption("Distinct patients are counted within each row’s month, specialty, and visit type.")
    display_table(
        selected.rename(
            columns={
                "admission_month": "Month",
                "specialty": "Specialty",
                "visit_type": "Visit type",
                "encounter_count": "Encounters",
                "distinct_patient_count": "Distinct patients",
                "unresolved_patient_encounters": "Unresolved patient links",
            }
        ).drop(columns="specialty_id"),
        "specialty-activity.csv",
    )


def diagnosis_pairs(frame: pd.DataFrame) -> None:
    search, count = st.columns([2, 1])
    code = search.text_input(
        "Find a diagnosis or procedure code",
        placeholder="Example: E11.9",
        key="pair_code",
    ).strip()
    limit = count.select_slider("Pairs shown", options=[10, 20, 50, 100, "All"], value=10)
    if code:
        frame = frame[
            frame["diagnosis_code"].str.contains(code, case=False, regex=False, na=False)
            | frame["procedure_code"].str.contains(code, case=False, regex=False, na=False)
        ]
    selected = (frame.head(limit) if isinstance(limit, int) else frame).copy()
    if selected.empty:
        st.info("No pairs match this search.")
        return

    selected["pair"] = selected["diagnosis_code"] + " / " + selected["procedure_code"]
    chart = (
        alt.Chart(selected.head(20))
        .mark_bar(color="#087c71", cornerRadiusEnd=3)
        .encode(
            x=alt.X("encounter_count:Q", title="Encounters containing the pair"),
            y=alt.Y("pair:N", sort="-x", title=None),
            tooltip=[
                "diagnosis_code:N",
                "procedure_code:N",
                alt.Tooltip("encounter_count:Q", format=","),
            ],
        )
        .properties(height=max(220, min(len(selected), 20) * 24))
    )
    show_chart(chart)
    st.caption("Each pair counts once per encounter. The chart shows up to 20 pairs.")
    display_table(
        selected.drop(columns="pair").rename(
            columns={
                "diagnosis_code": "Diagnosis code",
                "procedure_code": "Procedure code",
                "encounter_count": "Encounters",
            }
        ),
        "diagnosis-procedure-pairs.csv",
    )


def thirty_day_readmissions(frame: pd.DataFrame) -> None:
    measure = st.radio(
        "Return window",
        ["Days 1–30", "Days 0–30 (same day included)"],
        horizontal=True,
        key="readmission_window",
    )
    rate_column = (
        "readmission_pct_1_to_30" if measure == "Days 1–30" else "readmission_pct_0_to_30"
    )
    count_column = (
        "readmitted_encounters" if measure == "Days 1–30" else "readmitted_including_same_day"
    )
    network_rows = frame.loc[frame["network_total"]]
    if not network_rows.empty:
        network = network_rows.iloc[0]
        rate = f"{network[rate_column]:.2f}%" if pd.notna(network[rate_column]) else "—"
        cells = st.columns(3)
        cells[0].metric("Network rate", rate, border=True)
        cells[1].metric(
            "Eligible index encounters", f"{network['eligible_encounters']:,}", border=True
        )
        cells[2].metric("Encounters with a return", f"{network[count_column]:,}", border=True)

    by_specialty = frame.loc[~frame["network_total"]].copy()
    by_specialty["rate"] = pd.to_numeric(by_specialty[rate_column])
    chart = (
        alt.Chart(by_specialty.dropna(subset=["rate"]))
        .mark_bar(
            color="#087c71",
            cornerRadiusEnd=3,
        )
        .encode(
            x=alt.X("rate:Q", title="Readmission rate (%)"),
            y=alt.Y("specialty:N", sort="-x", title=None),
            tooltip=[
                "specialty:N",
                alt.Tooltip("rate:Q", title="Rate (%)", format=".2f"),
                alt.Tooltip("eligible_encounters:Q", title="Eligible visits", format=","),
            ],
        )
        .properties(height=max(200, len(by_specialty) * 25))
    )
    show_chart(chart)
    st.caption(
        "Rates use the original visit’s specialty and require a complete observed 30-day window."
    )
    display_table(
        frame.drop(columns=["network_total", "specialty_id"]).rename(
            columns={
                "specialty": "Specialty",
                "eligible_encounters": "Eligible visits",
                "readmitted_encounters": "Returns, days 1–30",
                "readmission_pct_1_to_30": "Rate, days 1–30 (%)",
                "readmitted_including_same_day": "Returns, days 0–30",
                "readmission_pct_0_to_30": "Rate, days 0–30 (%)",
            }
        ),
        "thirty-day-readmissions.csv",
    )


def specialty_revenue(frame: pd.DataFrame) -> None:
    selected = filter_by_specialty_and_year(frame, "billing_month")
    if selected.empty:
        st.info("No billing rows match these filters.")
    for card, field, label in zip(
        st.columns(2),
        ["recorded_paid_amount", "recorded_charge_amount"],
        ["Recorded paid", "Recorded charges"],
        strict=True,
    ):
        amounts = selected[field].dropna()
        card.metric(
            label, f"{sum(amounts, Decimal(0)):,.2f}" if not amounts.empty else "—", border=True
        )
    amounts = selected.dropna(subset=["billing_month"]).copy()
    fields = {"recorded_paid_amount": "Recorded paid", "recorded_charge_amount": "Recorded charges"}
    for field in fields:
        amounts[field] = pd.to_numeric(amounts[field])
    monthly = amounts.groupby("billing_month", as_index=False)[list(fields)].sum(min_count=1)
    chart_data = monthly.rename(columns=fields).melt(
        "billing_month", var_name="measure", value_name="amount"
    )
    chart = (
        alt.Chart(chart_data)
        .mark_line(point=True, strokeWidth=2.5)
        .encode(
            x=alt.X("billing_month:T", title="Billing month", axis=alt.Axis(format="%b %Y")),
            y=alt.Y("amount:Q", title="Amount"),
            color=alt.Color(
                "measure:N", title=None, scale=alt.Scale(domain=list(fields.values()), range=COLORS)
            ),
            tooltip=[
                alt.Tooltip("billing_month:T", title="Billing month", format="%b %Y"),
                alt.Tooltip("measure:N", title="Measure"),
                alt.Tooltip("amount:Q", format=",.2f"),
            ],
        )
        .properties(height=280)
    )
    show_chart(chart)
    st.caption(
        "Paid and charged amounts use the bill’s month. Unmatched bills remain under Unattributed specialty."
    )
    display_table(
        selected.drop(columns="specialty_id").rename(
            columns={column: column.replace("_", " ").capitalize() for column in selected.columns}
        ),
        "specialty-revenue.csv",
    )


def reports_page(batch: PublishedBatch) -> None:
    selected = st.selectbox(
        "Report", list(REPORTS), format_func=REPORTS.__getitem__, key="live_report"
    )
    frame = live_report(selected, batch)
    if frame.empty:
        st.info("This batch has no rows for the selected report.")
        return
    handlers = {
        ACTIVITY: specialty_activity,
        PAIRS: diagnosis_pairs,
        READMISSIONS: thirty_day_readmissions,
        REVENUE: specialty_revenue,
    }
    handlers[selected](frame)


def demand_planner_page(batch: PublishedBatch) -> None:
    page_header(
        "Specialty Demand Planner",
        "Replay recorded visit demand against a planned daily limit",
        batch=batch,
    )
    rows = cast(list[DemandObservation], live_report(DEMAND, batch).to_dict(orient="records"))
    network_days = {row["admission_date"] for row in rows}
    months = review_months(network_days)
    specialists = {
        int(row["specialty_id"]): row["specialty"] for row in rows if row["specialty"] is not None
    }
    if not months or not specialists:
        st.info(
            f"This batch needs a review month and {REFERENCE_WEEKS} preceding calendar weeks of data."
        )
        return

    names = list(specialists.values())
    labels = {
        key: f"{name} ({key})" if names.count(name) > 1 else name
        for key, name in specialists.items()
    }
    choices = sorted(specialists, key=labels.__getitem__)
    with st.container(border=True, key="planner_controls"):
        first, second, third = st.columns(3)
        specialty = first.selectbox(
            "Specialty", choices, format_func=labels.__getitem__, key="planner_specialty"
        )
        visit_type = second.selectbox(
            "Visit type",
            ["Outpatient", "Inpatient", "Emergency", "All visit types"],
            key="planner_visit_type",
        )
        month = third.selectbox(
            "Replay month",
            months,
            format_func=lambda day: day.strftime("%B %Y"),
            key="planner_month",
        )
        visits: dict[date, int] = {}
        for row in rows:
            if row["specialty_id"] == specialty and (
                visit_type == "All visit types" or row["visit_type"] == visit_type.lower()
            ):
                day = row["admission_date"]
                visits[day] = visits.get(day, 0) + row["encounter_count"]

        samples = reference_demand(month, network_days, visits)
        if not samples:
            st.info("The extract has no observed days in this reference window.")
            return
        capacity_default = ceil(mean(count for _, count in samples))
        scope = f"{specialty}_{visit_type}_{month.isoformat()}"
        capacity = st.number_input(
            "Planned visits per day",
            min_value=0,
            value=capacity_default,
            step=1,
            key=f"planner_capacity_{scope}",
            help="The initial value rounds up average recorded demand in the reference period. Enter the capacity you want to test.",
        )
        limits = [capacity] * len(WEEKDAYS)
        if st.checkbox("Set capacity by day of the week", key="planner_weekday_limits"):
            for start, end in ((0, 4), (4, 7)):
                for position, column in zip(
                    range(start, end), st.columns(end - start), strict=True
                ):
                    limits[position] = column.number_input(
                        WEEKDAYS[position],
                        min_value=0,
                        value=capacity,
                        step=1,
                        key=f"planner_limit_{scope}_{capacity}_{position}",
                    )

    history = weekday_demand(samples)
    replay = replay_month(month, network_days, visits, limits)
    excess_days = sum(bool(day.visits_above_capacity) for day in replay.days)
    hidden_days = sum(day.hidden_by_average for day in replay.days)
    excess_visits = sum(day.visits_above_capacity or 0 for day in replay.days)
    with st.container(key="overview_metrics"):
        for card, label, value in zip(
            st.columns(4),
            (
                "Average visits/day",
                "Days above capacity",
                "Hidden busy days",
                "Visits above capacity",
            ),
            (
                f"{replay.average_visits:.1f}" if replay.average_visits is not None else "—",
                str(excess_days),
                str(hidden_days),
                f"{excess_visits:,}",
            ),
            strict=True,
        ):
            help_text = (
                "The monthly average fits that day's limit, but the actual visit count exceeded it."
                if label == "Hidden busy days"
                else None
            )
            card.metric(label, value, border=True, help=help_text)

    with st.container(border=True, key="planner_analysis"):
        weekly_tab, replay_tab = st.tabs(["Weekday profile", "Month replay"])
        with weekly_tab:
            start, end = reference_period(month)
            st.caption(
                f"Reference window · {start:%d %b %Y} to {(end - timedelta(days=1)):%d %b %Y} "
                f"· {len(samples)} of {7 * REFERENCE_WEEKS} network-observed days"
            )
            weekly = pd.DataFrame(
                [
                    {
                        "Weekday": item.weekday,
                        "Observed days": item.sample_days,
                        "Median": item.median_visits,
                        "90th percentile": item.high_visits,
                        "Planned visits": limit,
                        "Capacity check": "No observations"
                        if item.high_visits is None
                        else (
                            "Above planned capacity"
                            if item.high_visits > limit
                            else "Within planned capacity"
                        ),
                    }
                    for item, limit in zip(history, limits, strict=True)
                ]
            )
            measures = ["Median", "90th percentile", "Planned visits"]
            series = weekly.melt(
                "Weekday", value_vars=measures, var_name="Measure", value_name="Visits"
            )
            chart = (
                alt.Chart(series)
                .mark_bar(cornerRadiusEnd=3)
                .encode(
                    x=alt.X("Visits:Q", title="Visits per day"),
                    y=alt.Y("Weekday:N", sort=list(WEEKDAYS), title=None),
                    yOffset=alt.YOffset("Measure:N", sort=measures),
                    color=alt.Color(
                        "Measure:N",
                        title=None,
                        legend=alt.Legend(orient="top"),
                        scale=alt.Scale(domain=measures, range=["#087c71", "#b96637", "#526b83"]),
                    ),
                    tooltip=["Weekday:N", "Measure:N", alt.Tooltip("Visits:Q", format=".1f")],
                )
                .properties(height=280)
            )
            show_chart(chart)
            st.caption(
                "The 90th percentile shows a busy-day reference. It is calculated from recorded visits in the prior weeks."
            )
            display_table(weekly, "specialty-weekday-profile.csv")

        with replay_tab:
            daily = pd.DataFrame(
                [
                    {
                        "Date": day.date,
                        "Weekday": WEEKDAYS[day.date.weekday()],
                        "Observed visits": day.visits,
                        "Planned visits": day.capacity,
                        "Visits above capacity": day.visits_above_capacity,
                        "Hidden by monthly average": day.hidden_by_average,
                        "Capacity check": "Coverage unknown"
                        if day.visits is None
                        else (
                            "Above planned capacity"
                            if day.visits_above_capacity
                            else "Within planned capacity"
                        ),
                    }
                    for day in replay.days
                ]
            )
            chart = alt.Chart(daily).encode(
                x=alt.X(
                    "Date:T",
                    title="Admission date",
                    scale=alt.Scale(type="utc"),
                    axis=alt.Axis(format="%d %b"),
                )
            )
            observed = chart.mark_bar(size=12).encode(
                y=alt.Y("Observed visits:Q", title="Visits per day"),
                color=alt.Color(
                    "Capacity check:N",
                    title=None,
                    legend=alt.Legend(orient="top"),
                    scale=alt.Scale(
                        domain=["Within planned capacity", "Above planned capacity"],
                        range=["#087c71", "#b96637"],
                    ),
                ),
                tooltip=[
                    alt.Tooltip("Date:T", format="%d %b %Y"),
                    "Observed visits:Q",
                    "Planned visits:Q",
                    "Visits above capacity:Q",
                    "Hidden by monthly average:N",
                ],
            )
            limit_line = chart.mark_line(
                color="#526b83", strokeDash=[6, 4], interpolate="step-after"
            ).encode(
                y=alt.Y("Planned visits:Q", title="Visits per day"),
            )
            show_chart(alt.layer(observed, limit_line).properties(height=280))
            unknown_days = sum(day.visits is None for day in replay.days)
            st.caption(
                f"Dashed line shows planned visits. {len(replay.days) - unknown_days} of {len(replay.days)} days "
                "were observed. A busy day is hidden when the month's average fits its limit but the day's volume exceeds it."
            )
            display_table(daily, "specialty-demand-month-replay.csv")
    st.caption(
        "Planning comparison only. Observed visits reflect service use in this extract. "
        "Staffing, appointment availability, bed occupancy, and unmet demand require separate data."
    )


def read_benchmark_evidence() -> pd.DataFrame:
    tables = [
        pd.read_csv(DOCS / "evidence" / directory / "timings.csv").assign(layer=label)
        for directory, label in zip(("baseline", "reporting"), LAYERS, strict=True)
    ]
    return pd.concat(tables, ignore_index=True)


def benchmarks() -> None:
    scale_control, phase_control = st.columns(2)
    scale = scale_control.radio(
        "Extract size",
        [4, 12],
        format_func=lambda value: f"{value}×",
        horizontal=True,
        key="benchmark_scale",
    )
    phase = phase_control.radio(
        "Measurement",
        ["warm", "postgres_cold"],
        format_func={"warm": "Warm median", "postgres_cold": "PostgreSQL-cold run"}.get,
        horizontal=True,
        key="benchmark_phase",
    )
    runs = read_benchmark_evidence()
    filtered = runs.loc[(runs["scale"] == scale) & (runs["phase"] == phase)].copy()
    summary = filtered.groupby(["query", "layer"], as_index=False)["execution_ms"].median()
    summary["Report"] = summary["query"].map(REPORTS)
    summary["Seconds"] = summary["execution_ms"] / 1000
    chart = (
        alt.Chart(summary)
        .mark_bar(cornerRadiusEnd=3)
        .encode(
            x=alt.X("Seconds:Q", title="Execution time (seconds)"),
            y=alt.Y("Report:N", sort=list(REPORTS.values()), title=None),
            yOffset=alt.YOffset("layer:N", sort=LAYERS),
            color=alt.Color("layer:N", title=None, scale=alt.Scale(domain=LAYERS, range=COLORS)),
            tooltip=[
                "Report:N",
                alt.Tooltip("layer:N", title="Layer"),
                alt.Tooltip("Seconds:Q", format=".3f"),
            ],
        )
        .properties(height=290)
    )
    show_chart(chart)
    matrix = summary.pivot(index="query", columns="layer", values="Seconds").reindex(list(REPORTS))[
        LAYERS
    ]
    comparison = matrix.rename(index=REPORTS).rename_axis("Report").reset_index()
    comparison["Baseline ÷ reporting"] = comparison[LAYERS[0]] / comparison[LAYERS[1]]
    st.dataframe(  # pyright: ignore[reportUnknownMemberType]
        comparison,
        hide_index=True,
        width="stretch",
        column_config={
            "Clinical baseline": st.column_config.NumberColumn(
                "Clinical baseline (s)", format="%.3f"
            ),
            "Reporting layer": st.column_config.NumberColumn("Reporting layer (s)", format="%.3f"),
            "Baseline ÷ reporting": st.column_config.NumberColumn(format="%.2f×"),
        },
    )
    st.caption(
        "One cold run after a PostgreSQL restart and five warm runs per query. Host filesystem cache may have remained warm."
    )

    with st.expander("Refresh cost and 4× statistics follow-up"):
        root = DOCS / "evidence" / "reporting"
        for factor in (4, 12):
            with (root / f"scale-{factor}" / "initial_refresh.json").open(encoding="utf-8") as data:
                initial = json.load(data)
            st.write(f"**{factor}× initial refresh:** {initial['wall_seconds']:.1f} seconds")
        replacement = json.loads(
            (root / "scale-4" / "replacement_refresh.json").read_text(encoding="utf-8")
        )
        st.write(f"**4× replacement refresh:** {replacement['wall_seconds']:.1f} seconds")
        st.caption("Refresh wall time includes validation and commit.")
        stats = DOCS / "evidence" / "reporting" / "scale-4" / "dimension-stats"
        if stats.is_dir():
            detail: list[dict[str, str | float]] = []
            for report in (ACTIVITY, REVENUE):
                item: dict[str, str | float] = {"Report": REPORTS[report]}
                for phase_name in ("before", "after"):
                    plans = json.loads(
                        (stats / phase_name / f"{report}.json").read_text(encoding="utf-8")
                    )
                    warm = [
                        plan["explain"]["Execution Time"]
                        for plan in plans
                        if plan["phase"] == "warm"
                    ]
                    item[f"{phase_name.title()} (s)"] = pd.Series(warm).median() / 1000
                detail.append(item)
            st.markdown(
                "**4× warm results before and after analyzing date and specialty dimensions**"
            )
            st.dataframe(  # pyright: ignore[reportUnknownMemberType]
                pd.DataFrame(detail),
                hide_index=True,
                width="stretch",
                column_config={
                    label: st.column_config.NumberColumn(format="%.3f")
                    for label in ("Before (s)", "After (s)")
                },
            )
    st.download_button(
        "Download benchmark notes",
        (DOCS / "05-reporting-performance.md").read_bytes(),
        file_name="05-reporting-performance.md",
        mime="text/markdown",
    )


def architecture() -> None:
    with st.container(key="evidence_flow"):
        stages = [
            (
                "source_stage",
                "Clinical extract",
                "Eight source tables supply the local lab snapshot.",
            ),
            (
                "refresh_stage",
                "Transactional refresh",
                "Resolve links, calculate returns and code pairs, then validate the batch.",
            ),
            (
                "reporting_stage",
                "Reporting schema",
                "Serve reports from published visit, bill, and pair facts.",
            ),
        ]
        for panel, (key, label, description) in zip(st.columns(3), stages, strict=True):
            with panel, st.container(border=True, key=key):
                st.subheader(label)
                st.write(description)

    with st.container(border=True, key="architecture_views"):
        visual, decisions = st.tabs(["Database diagrams", "Decision records"])
        with visual:
            diagram = st.radio(
                "Schema", ["Reporting", "Clinical source"], horizontal=True, key="schema_diagram"
            )
            if diagram == "Reporting":
                st.image(str(DIAGRAMS / "reporting-erd.png"), width="stretch")
                st.caption(
                    "Reporting diagram snapshot. The DBML includes the refresh ledger and provenance links."
                )
                file = DIAGRAMS / "reporting_erd.dbml"
            else:
                st.image(str(DIAGRAMS / "source-erd.png"), width="stretch")
                st.caption(
                    "The supplied clinical schema declares primary keys and no foreign keys."
                )
                file = DIAGRAMS / "source_erd.dbml"
            st.download_button(
                "Download editable DBML", file.read_bytes(), file_name=file.name, mime="text/plain"
            )
        with decisions:
            files = sorted((DOCS / "adr").glob("ADR-*.md"))
            chosen = st.selectbox(
                "Decision record",
                files,
                format_func=lambda file: (
                    file.read_text(encoding="utf-8").splitlines()[0].removeprefix("# ")
                ),
            )
            body = chosen.read_text(encoding="utf-8")
            # Repository-relative links resolve when the document is opened in
            # the checkout. Offer the original document for the review.
            st.download_button(
                "Download decision record",
                body.encode("utf-8"),
                file_name=chosen.name,
                mime="text/markdown",
            )
            preview = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", body)
            preview = re.sub(r"\[([^\]]+)\]\((?!https?://)[^)]+\)", r"\1", preview)
            st.markdown(preview)


def main() -> None:
    st.set_page_config(page_title="HealthTech Analytics", layout="wide")
    st.html(ROOT / "review_styles.css")
    st.sidebar.html(
        '<div class="review-brand"><span aria-hidden="true" class="review-brand-mark">+</span>'
        "<div><strong>HealthTech</strong><span>Analytics lab</span></div></div>"
    )
    page = st.sidebar.radio(
        "Review section",
        ("Overview", "Live reports", "Demand planner", "Benchmarks", "Architecture"),
        label_visibility="collapsed",
        key="review_section",
    )
    st.sidebar.divider()
    st.sidebar.caption("Local PostgreSQL lab")
    if page == "Benchmarks":
        page_header(
            "Benchmark comparison", "Recorded PostgreSQL execution times from disposable databases"
        )
        with st.container(border=True, key="benchmark_body"):
            benchmarks()
        return
    if page == "Architecture":
        page_header("Architecture and decisions")
        architecture()
        return

    try:
        batch = current_batch()
        if batch is None:
            page_header("HealthTech Analytics")
            st.info(
                "The local reporting database has no published batch. Run the refresh in the project README."
            )
        elif page == "Overview":
            overview(batch)
        elif page == "Demand planner":
            demand_planner_page(batch)
        else:
            page_header("Live reports", batch=batch)
            with st.container(border=True, key="report_body"):
                reports_page(batch)
    except PublicationChanged:
        st.warning("A new batch was published while this report was loading.")
        if st.button("Load latest batch"):
            st.rerun()
    except psycopg.errors.QueryCanceled:
        st.error("The report exceeded its 15-second database limit.")
        if st.button("Retry report"):
            st.rerun()
    except psycopg.errors.UndefinedTable:
        st.error(
            "The local reporting tables are missing. Run ./setup-lab from the repository root."
        )
    except psycopg.OperationalError:
        st.error(
            "Could not connect to PostgreSQL. Check the Compose service and your .env settings."
        )
        if st.button("Retry connection"):
            st.rerun()
    except psycopg.Error:
        st.error(
            "PostgreSQL rejected the report. Verify the local reporting setup before retrying."
        )


if __name__ == "__main__":
    main()
