"""App categories and the addiction rule built on them.

A user has an addiction type when their mean daily minutes in one of the eight addiction
categories reach that category's threshold (config/app_categories.json). The primary type is
the category with the highest ratio to its threshold.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "app_categories.json"
OTHER = "other"
NO_ADDICTION = "none"


@lru_cache(maxsize=1)
def load_categories(path: Path = CONFIG_PATH) -> dict[str, dict[str, object]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    categories = data["categories"]
    if OTHER not in categories:
        raise ValueError("app_categories.json must define an 'other' bucket")
    return categories


def addiction_categories() -> tuple[str, ...]:
    """The eight categories that define addiction types, in config order."""
    return tuple(
        name for name, spec in load_categories().items() if name != OTHER
    )


def thresholds() -> dict[str, float]:
    return {
        name: float(spec["threshold_minutes_per_day"])
        for name, spec in load_categories().items()
        if name != OTHER
    }


def package_to_category() -> dict[str, str]:
    """Map real and synthetic package names to categories; unknown packages are 'other'."""
    mapping: dict[str, str] = {}
    for name, spec in load_categories().items():
        for package in [*spec["packages"], spec["synthetic_package"]]:
            if package in mapping:
                raise ValueError(f"package {package} is mapped to two categories")
            mapping[package] = name
    return mapping


def category_for_package(package_name: str) -> str:
    return package_to_category().get(package_name, OTHER)


def classify_addiction(mean_daily_minutes: pd.DataFrame) -> pd.DataFrame:
    """Classify rows of mean daily minutes (one column per addiction category).

    Returns, per row: `primary_addiction_type` (highest threshold ratio, or 'none'),
    `flagged_categories` (categories at or above threshold, comma-separated, may be empty),
    `flagged_category_count`, and `max_threshold_ratio`.
    """
    limits = thresholds()
    missing = set(limits).difference(mean_daily_minutes.columns)
    if missing:
        raise ValueError(f"mean_daily_minutes is missing categories: {sorted(missing)}")
    ratios = mean_daily_minutes.loc[:, list(limits)].astype(float) / pd.Series(limits)
    max_ratio = ratios.max(axis=1)
    flagged = ratios >= 1
    primary = ratios.idxmax(axis=1).where(max_ratio >= 1, NO_ADDICTION)
    flagged_names = flagged.apply(
        lambda row: ",".join(name for name, hit in row.items() if hit), axis=1
    )
    return pd.DataFrame(
        {
            "primary_addiction_type": primary,
            "flagged_categories": flagged_names,
            "flagged_category_count": flagged.sum(axis=1).astype(int),
            "max_threshold_ratio": max_ratio,
        },
        index=mean_daily_minutes.index,
    )
