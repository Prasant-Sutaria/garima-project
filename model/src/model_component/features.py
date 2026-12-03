"""Feature extraction for the daily-snapshot format, using app categories.

Each app package is mapped to a category (config/app_categories.json). Features are the mean daily
minutes in each addiction category, how many categories reach their threshold, and the largest
ratio of a category's minutes to its threshold. Age, gender and profession are not used.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from model_component.app_categories import (
    addiction_categories,
    category_for_package,
    classify_addiction,
)

SOURCE = "synthetic"
FORBIDDEN_COLUMNS = {"registration_id", "user_id", "payload_enc"}
NUMERIC_FEATURES = (
    "mean_daily_screen_on_seconds",
    "mean_daily_unlock_count",
    "mean_daily_launch_count",
    "mean_session_seconds",
    "top_app_share",
    "weekend_usage_shift",
    "usage_trend_per_day",
)
CATEGORY_FEATURES = tuple(f"mean_minutes_{name}" for name in addiction_categories())
THRESHOLD_FEATURES = ("flagged_category_count", "max_threshold_ratio")
FEATURE_COLUMNS = (*NUMERIC_FEATURES, *CATEGORY_FEATURES, *THRESHOLD_FEATURES)
DRIVER_LABELS = {
    "mean_daily_screen_on_seconds": "average daily screen-on time",
    "mean_daily_unlock_count": "average daily unlock count",
    "mean_daily_launch_count": "average daily app launches",
    "mean_session_seconds": "average app foreground time per launch",
    "top_app_share": "share of foreground time in the most-used app",
    "weekend_usage_shift": "difference between weekend and weekday use",
    "usage_trend_per_day": "change in foreground use over the period",
    **{
        feature: f"average daily minutes in {name.replace('_', ' ')}"
        for feature, name in zip(CATEGORY_FEATURES, addiction_categories(), strict=True)
    },
    "flagged_category_count": "number of addiction categories at or above threshold",
    "max_threshold_ratio": "highest ratio of category minutes to its threshold",
}


def build_feature_table(daily_usage: pd.DataFrame) -> pd.DataFrame:
    """Aggregate synthetic daily snapshots into one row per participant-period."""
    if not isinstance(daily_usage, pd.DataFrame) or daily_usage.empty:
        raise ValueError("daily_usage must be a non-empty dataframe")
    forbidden = FORBIDDEN_COLUMNS.intersection(daily_usage.columns)
    if forbidden:
        raise ValueError(f"forbidden identifier or payload columns: {sorted(forbidden)}")
    if "source" not in daily_usage or set(daily_usage["source"].unique()) != {SOURCE}:
        raise ValueError("only source=synthetic data is accepted")
    if "synthetic_id" not in daily_usage or not daily_usage["synthetic_id"].map(
        lambda value: isinstance(value, str) and value.startswith("synthetic-")
    ).all():
        raise ValueError("synthetic_id values must use the synthetic- prefix")

    required = {
        "synthetic_id",
        "period",
        "date",
        "enrollment_date",
        "screen_on_seconds",
        "unlock_count",
        "apps_json",
    }
    missing = required.difference(daily_usage.columns)
    if missing:
        raise ValueError(f"daily_usage is missing columns: {sorted(missing)}")

    data = daily_usage.copy()
    data["date"] = pd.to_datetime(data["date"], errors="raise")
    data["enrollment_date"] = pd.to_datetime(data["enrollment_date"], errors="raise")
    for column in ("screen_on_seconds", "unlock_count", "period"):
        data[column] = pd.to_numeric(data[column], errors="raise")
        if (data[column] < 0).any():
            raise ValueError(f"{column} values must be non-negative")

    records: list[dict[str, object]] = []
    for (synthetic_id, period), group in data.groupby(
        ["synthetic_id", "period"], sort=True, observed=True
    ):
        days: list[dict[str, object]] = []
        app_totals: dict[str, int] = {}
        category_seconds = dict.fromkeys(addiction_categories(), 0)
        total_launches = 0
        for row in group.sort_values("date").itertuples(index=False):
            try:
                apps = json.loads(row.apps_json)
            except (TypeError, json.JSONDecodeError) as error:
                raise ValueError("apps_json must be valid JSON") from error
            if not isinstance(apps, list):
                raise ValueError("apps_json must contain a list")
            day_foreground = 0
            day_launches = 0
            for app in apps:
                if not isinstance(app, dict) or set(app) != {
                    "package_name",
                    "foreground_seconds",
                    "launch_count",
                }:
                    raise ValueError("each app must contain only its package and usage totals")
                seconds = int(app["foreground_seconds"])
                launches = int(app["launch_count"])
                if seconds < 0 or launches < 0:
                    raise ValueError("app usage totals must be non-negative")
                day_foreground += seconds
                day_launches += launches
                app_totals[app["package_name"]] = (
                    app_totals.get(app["package_name"], 0) + seconds
                )
                category = category_for_package(app["package_name"])
                if category in category_seconds:
                    category_seconds[category] += seconds
            total_launches += day_launches
            days.append(
                {
                    "date": row.date,
                    "screen_on_seconds": int(row.screen_on_seconds),
                    "unlock_count": int(row.unlock_count),
                    "foreground_seconds": day_foreground,
                    "launch_count": day_launches,
                }
            )

        day_table = pd.DataFrame(days).sort_values("date")
        mean_foreground = float(day_table["foreground_seconds"].mean())
        weekday_mean = float(
            day_table.loc[day_table["date"].dt.day_of_week < 5, "foreground_seconds"].mean()
        )
        weekend_mean = float(
            day_table.loc[day_table["date"].dt.day_of_week >= 5, "foreground_seconds"].mean()
        )
        if not np.isfinite(weekday_mean):
            weekday_mean = mean_foreground
        if not np.isfinite(weekend_mean):
            weekend_mean = mean_foreground
        day_positions = np.arange(len(day_table), dtype=float)
        trend_per_day = float(
            np.polyfit(day_positions, day_table["foreground_seconds"].to_numpy(), 1)[0]
        )
        total_foreground = int(day_table["foreground_seconds"].sum())
        day_count = len(day_table)
        records.append(
            {
                "source": SOURCE,
                "synthetic_id": synthetic_id,
                "period": int(period),
                "enrollment_date": group["enrollment_date"].iloc[0].date().isoformat(),
                "period_end": day_table["date"].max().date().isoformat(),
                **{
                    f"mean_minutes_{name}": seconds / 60 / day_count
                    for name, seconds in category_seconds.items()
                },
                "mean_daily_screen_on_seconds": float(day_table["screen_on_seconds"].mean()),
                "mean_daily_unlock_count": float(day_table["unlock_count"].mean()),
                "mean_daily_launch_count": float(day_table["launch_count"].mean()),
                "mean_session_seconds": (
                    total_foreground / total_launches if total_launches else 0.0
                ),
                "top_app_share": (
                    max(app_totals.values()) / sum(app_totals.values())
                    if sum(app_totals.values())
                    else 0.0
                ),
                "weekend_usage_shift": (
                    (weekend_mean - weekday_mean) / mean_foreground
                    if mean_foreground
                    else 0.0
                ),
                "usage_trend_per_day": trend_per_day,
            }
        )
    features = pd.DataFrame.from_records(records)
    category_minutes = features[list(CATEGORY_FEATURES)].set_axis(addiction_categories(), axis=1)
    classified = classify_addiction(category_minutes)
    features["primary_addiction_type"] = classified["primary_addiction_type"].to_numpy()
    features["flagged_categories"] = classified["flagged_categories"].to_numpy()
    features["flagged_category_count"] = classified["flagged_category_count"].to_numpy()
    features["max_threshold_ratio"] = classified["max_threshold_ratio"].to_numpy()
    return features
