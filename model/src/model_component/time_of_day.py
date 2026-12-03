"""Time-of-day phone usage from synthetic hourly category minutes.

Each participant's addiction types come from their mean daily minutes in each addiction category
(app_categories.classify_addiction). For everyone, and for each primary addiction type, the module
reports daily minutes, how they fall across the four dayparts, the peak daypart and peak hour, and
the minutes per category. Groups with fewer than MIN_GROUP_SIZE participants are suppressed.
"""

from __future__ import annotations

import pandas as pd

from model_component.app_categories import NO_ADDICTION, addiction_categories, classify_addiction
from model_component.synthetic import ALL_CATEGORIES, DAYPARTS, SOURCE, daypart_of_hour

MIN_GROUP_SIZE = 5
TYPE_ORDER = (*addiction_categories(), NO_ADDICTION)


def _category_minutes_per_day(frame: pd.DataFrame) -> pd.DataFrame:
    """Mean minutes per recorded day for each addiction category, one row per participant."""
    participant_days = frame.groupby("synthetic_id")["usage_date"].nunique()
    totals = frame.pivot_table(
        index="synthetic_id",
        columns="category",
        values="screen_minutes",
        aggfunc="sum",
        fill_value=0.0,
    )
    categories = list(addiction_categories())
    totals = totals.reindex(index=participant_days.index, columns=categories, fill_value=0.0)
    return totals.div(participant_days, axis=0)


def _profile(rows: pd.DataFrame) -> dict[str, object]:
    participants = int(rows["synthetic_id"].nunique())
    if participants < MIN_GROUP_SIZE:
        return {
            "participants": participants,
            "suppressed": True,
            "reason": f"fewer than {MIN_GROUP_SIZE} participants",
        }

    participant_days = int(rows[["synthetic_id", "usage_date"]].drop_duplicates().shape[0])
    per_hour = (
        rows.groupby("hour")["screen_minutes"].sum().reindex(range(24), fill_value=0.0)
        / participant_days
    )
    per_daypart = (
        rows.groupby("daypart")["screen_minutes"].sum().reindex(DAYPARTS, fill_value=0.0)
        / participant_days
    )
    category_daypart = (
        rows.pivot_table(
            index="category",
            columns="daypart",
            values="screen_minutes",
            aggfunc="sum",
            fill_value=0.0,
        )
        .reindex(index=ALL_CATEGORIES, columns=list(DAYPARTS), fill_value=0.0)
        .div(participant_days)
    )

    total_minutes = float(per_hour.sum())
    category_hourly = (
        rows.pivot_table(
            index="category", columns="hour", values="screen_minutes", aggfunc="sum", fill_value=0.0
        )
        .reindex(index=ALL_CATEGORIES, columns=range(24), fill_value=0.0)
        .div(participant_days)
    )
    has_usage = total_minutes > 0
    return {
        "participants": participants,
        "suppressed": False,
        "mean_daily_hours": total_minutes / 60,
        "daypart_minutes_per_day": {name: float(value) for name, value in per_daypart.items()},
        "daypart_shares": {
            name: float(value / total_minutes) if has_usage else 0.0
            for name, value in per_daypart.items()
        },
        "peak_daypart": max(DAYPARTS, key=lambda name: per_daypart[name]) if has_usage else None,
        "peak_hour": int(per_hour.idxmax()) if has_usage else None,
        "hourly_minutes_per_day": [float(value) for value in per_hour],
        "category_hourly_minutes_per_day": {
            category: [float(value) for value in row]
            for category, row in category_hourly.iterrows()
        },
        "category_minutes_per_day": {
            name: float(value) for name, value in category_daypart.sum(axis=1).items()
        },
        "category_daypart_minutes_per_day": {
            category: {daypart: float(value) for daypart, value in row.items()}
            for category, row in category_daypart.iterrows()
        },
    }


def learn_time_of_day_patterns(hourly: pd.DataFrame) -> dict[str, object]:
    """Summarise when and how long synthetic participants use their phone, by addiction type."""
    if hourly.empty:
        raise ValueError("hourly usage must not be empty")
    if set(hourly["source"].unique()) != {SOURCE}:
        raise ValueError("time-of-day model accepts only source=synthetic rows")

    frame = hourly.drop(columns="source").copy()
    frame["usage_date"] = pd.to_datetime(frame["usage_date"])
    frame["daypart"] = frame["hour"].map(daypart_of_hour)

    classified = classify_addiction(_category_minutes_per_day(frame))
    frame["primary_addiction_type"] = frame["synthetic_id"].map(
        classified["primary_addiction_type"]
    )

    by_type = {
        addiction_type: _profile(frame[frame["primary_addiction_type"] == addiction_type])
        for addiction_type in TYPE_ORDER
        if (frame["primary_addiction_type"] == addiction_type).any()
    }
    return {
        "source": SOURCE,
        "status": "ok",
        "participants": int(frame["synthetic_id"].nunique()),
        "date_range": [
            frame["usage_date"].min().date().isoformat(),
            frame["usage_date"].max().date().isoformat(),
        ],
        "dayparts": {
            name: [hour for hour in range(24) if daypart_of_hour(hour) == name]
            for name in DAYPARTS
        },
        "participants_by_primary_addiction_type": {
            str(key): int(value)
            for key, value in classified["primary_addiction_type"].value_counts().items()
        },
        "overall": _profile(frame),
        "by_primary_addiction_type": by_type,
        "heatmap_hour_by_addiction_type": {
            "rows": list(by_type),
            "columns": list(range(24)),
            "unit": "minutes per participant-day",
            "values": [by_type[name].get("hourly_minutes_per_day") for name in by_type],
        },
        "method": {
            "addiction_types": "classify_addiction on mean minutes per recorded day per category",
            "uses_profession": False,
            "uses_age_or_gender": False,
            "minimum_group_size": MIN_GROUP_SIZE,
        },
    }
