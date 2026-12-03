"""Unified synthetic phone-usage generator, for demos, validation and pattern learning.

Each participant gets per-day minutes in every app category. Those minutes are generated once and
viewed two ways: hourly rows (time of day, per category) and daily snapshots in the daily-snapshot
format (features and label). The two views therefore always agree.

Everything here is synthetic: source=synthetic, IDs use the synthetic- prefix, and no age, gender
or profession is generated. The generator's planted profile is not stored; the model re-derives
addiction types from the minutes using config/app_categories.json.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from model_component.app_categories import (
    OTHER,
    addiction_categories,
    load_categories,
    thresholds,
)

SOURCE = "synthetic"
RNG_SEED = 20261124
START_DATE = pd.Timestamp("2026-01-05")  # a Monday
HOLDOUT_OFFSET_DAYS = 60
ENROLLMENT_SPREAD_DAYS = 14
HOURS = np.arange(24)
FLOOR = 0.03
BROAD_RHYTHM_SHARE = 0.75
WAKING_HOUR_WEIGHTS = np.array([0.1] * 6 + [0.5, 0.8] + [1.0] * 15 + [0.5])
DIRICHLET_CONCENTRATION = 60.0
HOUR_CAP_MINUTES = 60.0
LIGHT_DAY_PROBABILITY = 0.05
# Log-odds intercept, chosen so roughly a third of participant-periods are flagged.
LABEL_INTERCEPT = -2.0
MIN_RECORDED_MINUTES = 1.0
DAYPARTS = ("morning", "afternoon", "evening", "night")
ALL_CATEGORIES = (*addiction_categories(), OTHER)
PARTICIPANT_COLUMNS = ["synthetic_id", "enrollment_date"]
HOURLY_COLUMNS = ["synthetic_id", "usage_date", "hour", "category", "screen_minutes"]

# (centre hour, width in hours, relative weight), separately for weekdays and weekends.
Bump = tuple[float, float, float]
RHYTHMS: dict[str, dict[str, tuple[Bump, ...]]] = {
    "gaming": {
        "weekday": ((16.5, 2.0, 0.8), (21.5, 1.8, 1.6), (0.5, 1.5, 0.9)),
        "weekend": ((13.0, 3.0, 0.9), (21.5, 2.0, 1.8), (1.0, 1.5, 1.0)),
    },
    "binge_watching": {
        "weekday": ((21.5, 1.5, 1.5), (23.5, 1.2, 1.2)),
        "weekend": ((15.5, 2.5, 0.8), (21.5, 1.8, 1.8), (0.8, 1.5, 1.0)),
    },
    "gambling": {
        "weekday": ((22.5, 1.5, 1.5), (1.5, 1.5, 1.2)),
        "weekend": ((21.0, 2.0, 1.2), (1.5, 1.5, 1.5)),
    },
    "stock_market": {
        "weekday": ((9.5, 1.0, 1.8), (12.5, 0.8, 0.8), (15.0, 1.0, 0.8)),
        "weekend": ((10.0, 2.0, 0.2),),
    },
    "e_shopping": {
        "weekday": ((12.8, 0.8, 0.8), (20.5, 1.5, 1.4)),
        "weekend": ((11.0, 2.5, 0.9), (20.0, 2.0, 1.4)),
    },
    "doom_scrolling": {
        "weekday": ((7.3, 0.8, 1.0), (12.8, 0.7, 0.8), (18.3, 1.0, 0.9), (22.8, 1.2, 1.6)),
        "weekend": ((9.5, 2.0, 1.0), (15.0, 2.5, 1.0), (23.0, 1.5, 1.8)),
    },
    "social_media": {
        "weekday": ((8.0, 1.0, 0.8), (12.5, 1.0, 0.8), (17.5, 1.5, 1.0), (21.0, 1.5, 1.4)),
        "weekend": ((10.5, 2.5, 1.0), (16.0, 2.5, 1.2), (21.0, 2.0, 1.6)),
    },
    "online_dating": {
        "weekday": ((21.5, 1.2, 1.0), (23.3, 1.0, 1.4)),
        "weekend": ((20.5, 1.5, 1.2), (23.5, 1.2, 1.6)),
    },
    OTHER: {
        "weekday": ((8.0, 3.0, 1.0), (13.0, 3.0, 1.0), (19.0, 3.0, 1.0)),
        "weekend": ((11.0, 4.0, 1.0), (17.0, 4.0, 1.0)),
    },
}
WEEKEND_FACTOR = {"stock_market": 0.1, "e_shopping": 1.2}
DEFAULT_WEEKEND_FACTOR = 1.1


@dataclass(frozen=True)
class SyntheticHourlyDataset:
    participants: pd.DataFrame
    hourly_usage: pd.DataFrame


@dataclass(frozen=True)
class SyntheticDataset:
    participants: pd.DataFrame
    hourly_usage: pd.DataFrame
    daily_usage: pd.DataFrame
    days_per_period: int


def daypart_of_hour(hour: int) -> str:
    """Four dayparts; night runs 21:00-05:59 and wraps past midnight."""
    if 6 <= hour <= 11:
        return "morning"
    if 12 <= hour <= 16:
        return "afternoon"
    if 17 <= hour <= 20:
        return "evening"
    return "night"


def rhythm_profile(
    bumps: tuple[Bump, ...], shift_hours: float = 0.0, *, business_hours: bool = False
) -> np.ndarray:
    """Broaden category rhythms, optionally constraining use to Indian market hours."""
    weights = np.full(24, FLOOR)
    broad_weights = np.full(24, FLOOR)
    for centre, width, weight in bumps:
        distance = np.abs(HOURS - (centre + shift_hours)) % 24
        distance = np.minimum(distance, 24 - distance)
        weights = weights + weight * np.exp(-0.5 * (distance / width) ** 2)
        broad_weights = broad_weights + weight * np.exp(-0.5 * (distance / (3 * width)) ** 2)
    weights *= WAKING_HOUR_WEIGHTS
    broad_weights *= WAKING_HOUR_WEIGHTS
    category_profile = weights / weights.sum()
    broad_profile = broad_weights / broad_weights.sum()
    profile = (1 - BROAD_RHYTHM_SHARE) * category_profile + BROAD_RHYTHM_SHARE * broad_profile
    if business_hours:
        market_weights = np.full(24, 0.02)
        # Hourly bins overlap 09:15-15:30 by 45, 60 and 30 minutes respectively.
        market_weights[9] = 0.75
        market_weights[10:15] = 1.0
        market_weights[15] = 0.5
        profile *= market_weights
    return profile / profile.sum()


def _median_minutes(
    category: str, primary: str | None, limits: dict[str, float]
) -> tuple[float, float]:
    """Median daily minutes and log-scale spread for one category of one participant."""
    if category == OTHER:
        return 60.0, 0.4
    if category == primary:
        return 1.2 * limits[category], 0.25
    return 0.35 * limits[category], 0.45


def generate_synthetic(
    participants: int = 300,
    days_per_period: int = 14,
    seed: int = RNG_SEED,
) -> SyntheticDataset:
    """Create synthetic minutes per participant, category, day and hour.

    Two periods of `days_per_period` days each. The last 20% of participants enrol after the
    others, so the time hold-out cohort starts after the training window ends.
    """
    if participants < 30:
        raise ValueError("participants must be at least 30 for grouped validation")
    if days_per_period < 7:
        raise ValueError("days_per_period must be at least 7")

    rng = np.random.default_rng(seed)
    limits = thresholds()
    options: list[str | None] = [*addiction_categories(), None]
    # 70% of participants have a planted primary category; the rest have none.
    option_probabilities = np.array([0.7 / len(addiction_categories())] * len(addiction_categories()) + [0.3])
    days = 2 * days_per_period
    training_count = participants - max(1, int(round(participants * 0.2)))

    people: list[dict[str, object]] = []
    hourly_rows: list[pd.DataFrame] = []
    for index in range(participants):
        is_holdout = index >= training_count
        enrollment = START_DATE + pd.Timedelta(
            days=(HOLDOUT_OFFSET_DAYS if is_holdout else 0) + index % ENROLLMENT_SPREAD_DAYS
        )
        synthetic_id = f"synthetic-{index + 1:06d}"
        people.append({"synthetic_id": synthetic_id, "enrollment_date": enrollment.date().isoformat()})

        primary = options[rng.choice(len(options), p=option_probabilities)]
        base: dict[str, float] = {}
        for category in ALL_CATEGORIES:
            median, spread = _median_minutes(category, primary, limits)
            base[category] = float(rng.lognormal(np.log(median), spread))
        shift = float(np.clip(rng.normal(0.0, 1.0), -2.0, 2.0))
        profiles = {
            (category, day_type): rhythm_profile(
                bumps, shift, business_hours=category == "stock_market" and day_type == "weekday"
            )
            for category, day_types in RHYTHMS.items()
            for day_type, bumps in day_types.items()
        }

        dates = pd.date_range(enrollment, periods=days, freq="D")
        minutes = np.zeros((days, len(ALL_CATEGORIES), 24))
        for day_index, date in enumerate(dates):
            weekend = date.day_of_week >= 5
            day_factor = float(rng.lognormal(0.0, 0.2))
            if rng.random() < LIGHT_DAY_PROBABILITY:
                day_factor *= 0.4  # travel, illness or phone away
            for category_index, category in enumerate(ALL_CATEGORIES):
                weekend_factor = WEEKEND_FACTOR.get(category, DEFAULT_WEEKEND_FACTOR) if weekend else 1.0
                total = base[category] * day_factor * weekend_factor * float(rng.lognormal(0.0, 0.2))
                day_type = "weekend" if weekend else "weekday"
                profile = profiles[(category, day_type)]
                minutes[day_index, category_index] = total * rng.dirichlet(
                    profile * DIRICHLET_CONCENTRATION
                )

        # Cap each hour across categories, then floor to 0.1 so rounding can never exceed the cap.
        hour_totals = minutes.sum(axis=1, keepdims=True)
        scale = np.minimum(1.0, HOUR_CAP_MINUTES / np.maximum(hour_totals, 1e-9))
        minutes = np.floor(minutes * scale * 10 + 1e-9) / 10
        # Digital Wellbeing reports whole minutes; sub-minute cells are dropped to keep the table compact.
        minutes[minutes < MIN_RECORDED_MINUTES] = 0.0

        day_index_grid, category_grid, hour_grid = np.nonzero(minutes > 0)
        hourly_rows.append(
            pd.DataFrame(
                {
                    "synthetic_id": synthetic_id,
                    "usage_date": dates.values[day_index_grid],
                    "hour": hour_grid,
                    "category": np.array(ALL_CATEGORIES)[category_grid],
                    "screen_minutes": minutes[day_index_grid, category_grid, hour_grid],
                }
            )
        )

    hourly = pd.concat(hourly_rows, ignore_index=True)
    hourly["usage_date"] = pd.to_datetime(hourly["usage_date"])
    hourly["source"] = SOURCE
    participant_frame = pd.DataFrame.from_records(people)
    daily = build_daily_snapshots(hourly, participant_frame, days_per_period, seed + 2)
    return SyntheticDataset(
        participants=participant_frame,
        hourly_usage=hourly.drop(columns="source"),
        daily_usage=daily,
        days_per_period=days_per_period,
    )


def build_daily_snapshots(
    hourly: pd.DataFrame,
    participants: pd.DataFrame,
    days_per_period: int,
    seed: int,
) -> pd.DataFrame:
    """Daily-snapshot rows (one per participant per day) summed from the hourly minutes."""
    rng = np.random.default_rng(seed)
    package_for = {name: spec["synthetic_package"] for name, spec in load_categories().items()}
    enrollment = dict(zip(participants["synthetic_id"], pd.to_datetime(participants["enrollment_date"]), strict=True))
    per_day = hourly.groupby(["synthetic_id", "usage_date", "category"], as_index=False)[
        "screen_minutes"
    ].sum()

    rows: list[dict[str, object]] = []
    for (synthetic_id, usage_date), group in per_day.groupby(["synthetic_id", "usage_date"], sort=True):
        apps: list[dict[str, object]] = []
        total_minutes = 0.0
        for category, minutes in zip(group["category"], group["screen_minutes"], strict=True):
            seconds = int(round(float(minutes) * 60))
            if seconds <= 0:
                continue
            apps.append(
                {
                    "package_name": package_for[category],
                    "foreground_seconds": seconds,
                    "launch_count": int(max(1, rng.poisson(float(minutes) / 6))),
                }
            )
            total_minutes += float(minutes)
        study_day = (usage_date - enrollment[synthetic_id]).days
        rows.append(
            {
                "source": SOURCE,
                "synthetic_id": synthetic_id,
                "enrollment_date": enrollment[synthetic_id].date().isoformat(),
                "period": study_day // days_per_period,
                "date": usage_date.date().isoformat(),
                "screen_on_seconds": sum(app["foreground_seconds"] for app in apps),
                "unlock_count": int(rng.poisson(0.2 * total_minutes + 2)),
                "apps_json": json.dumps(apps, separators=(",", ":")),
            }
        )
    return pd.DataFrame.from_records(rows)


def add_synthetic_questionnaire_label(
    feature_rows: pd.DataFrame,
    effect_scale: float = 1.0,
    seed: int = RNG_SEED + 1,
) -> pd.DataFrame:
    """Add a noisy, explicitly synthetic outcome derived from category usage features."""
    if effect_scale <= 0:
        raise ValueError("effect_scale must be greater than zero")
    if set(feature_rows["source"].unique()) != {SOURCE}:
        raise ValueError("synthetic labels can only be generated for source=synthetic")

    result = feature_rows.copy()
    rng = np.random.default_rng(seed)
    ratio = result["max_threshold_ratio"].clip(upper=4.0)
    noise = rng.normal(0, 0.8, size=len(result))
    logit = LABEL_INTERCEPT + effect_scale * (
        1.0 * ratio + 0.6 * result["flagged_category_count"]
    )
    probability = 1 / (1 + np.exp(-np.clip(logit + noise, -30, 30)))
    result["synthetic_questionnaire_score"] = probability * 100
    result["synthetic_risk_label"] = (probability >= 0.5).astype("int8")
    result["synthetic_effect_scale"] = effect_scale
    return result


def tag_dataset(participants: pd.DataFrame, hourly: pd.DataFrame) -> SyntheticHourlyDataset:
    """Normalise loaded rows and tag them source=synthetic."""
    hourly = hourly.assign(
        usage_date=pd.to_datetime(hourly["usage_date"]),
        screen_minutes=hourly["screen_minutes"].astype(float),
    )
    return SyntheticHourlyDataset(
        participants=participants.assign(source=SOURCE),
        hourly_usage=hourly.assign(source=SOURCE),
    )


def write_csv(dataset: SyntheticDataset, directory: Path) -> None:
    """Write participants.csv and hourly_usage.csv in the column order of the Postgres tables."""
    directory.mkdir(parents=True, exist_ok=True)
    dataset.participants[PARTICIPANT_COLUMNS].to_csv(
        directory / "participants.csv", index=False, lineterminator="\n"
    )
    hourly = dataset.hourly_usage[HOURLY_COLUMNS].copy()
    hourly["usage_date"] = hourly["usage_date"].dt.strftime("%Y-%m-%d")
    hourly.to_csv(
        directory / "hourly_usage.csv", index=False, float_format="%.1f", lineterminator="\n"
    )


def read_csv(directory: Path) -> SyntheticHourlyDataset:
    return tag_dataset(
        pd.read_csv(directory / "participants.csv"),
        pd.read_csv(directory / "hourly_usage.csv"),
    )
