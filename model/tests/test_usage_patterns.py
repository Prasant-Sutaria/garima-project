import sqlite3

import numpy as np
import pandas as pd
import pytest

from model_component.daily_patterns import train_daily_pattern_model
from model_component.postgres_source import load_real_daily_usage, load_synthetic_hourly_usage
from model_component.synthetic import DAYPARTS, SOURCE, generate_synthetic
from model_component.time_of_day import learn_time_of_day_patterns


def _synthetic_hourly(participants: int, seed: int) -> pd.DataFrame:
    return generate_synthetic(participants=participants, seed=seed).hourly_usage.assign(source=SOURCE)


def _real_daily(participants: int, days: int, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2026-01-05")  # a Monday
    rows = []
    for participant in range(1, participants + 1):
        base = rng.uniform(2.5, 4.5)
        for offset in range(days):
            day = start + pd.Timedelta(days=offset)
            weekend = day.day_of_week >= 5
            hours = base + 1.5 * weekend + rng.normal(0, 0.3)
            rows.append(
                {
                    "participant_index": participant,
                    "usage_date": day,
                    "screen_on_seconds": max(hours, 0.0) * 3600,
                    "unlock_count": 40,
                    "active_app_count": 8,
                    "source": "real",
                }
            )
    return pd.DataFrame(rows)


def test_real_loader_excludes_deactivated_and_manual_rows_and_hides_registration_ids():
    connection = sqlite3.connect(":memory:")
    connection.execute("ATTACH ':memory:' AS registry")
    connection.execute("CREATE TABLE registry.registrations (registration_id TEXT, status TEXT)")
    connection.execute(
        "CREATE TABLE usage_snapshots (registration_id TEXT, usage_date TEXT, "
        "\"trigger\" TEXT, screen_on_seconds REAL, unlock_count INT, active_app_count INT)"
    )
    connection.executemany(
        "INSERT INTO registry.registrations VALUES (?, ?)",
        [("a", "activated"), ("b", "deactivated"), ("c", "activated")],
    )
    connection.executemany(
        "INSERT INTO usage_snapshots VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("a", "2026-01-05", "scheduled", 3600, 10, 4),
            ("a", "2026-01-06", "scheduled", 7200, 12, 5),
            ("a", "2026-01-06", "manual", 999, 1, 1),
            ("b", "2026-01-05", "scheduled", 3600, 10, 4),
            ("c", "2026-01-05", "scheduled", 1800, 6, 3),
        ],
    )

    loaded = load_real_daily_usage(connection)

    assert len(loaded) == 3
    assert set(loaded["source"]) == {"real"}
    assert "registration_id" not in loaded.columns
    assert loaded["participant_index"].nunique() == 2
    assert 999 not in loaded["screen_on_seconds"].tolist()


def test_daily_model_rejects_non_real_rows():
    synthetic = _real_daily(12, 10).assign(source="synthetic")
    with pytest.raises(ValueError, match="source=real"):
        train_daily_pattern_model(synthetic)


def test_daily_model_reports_insufficient_data_for_small_groups():
    result = train_daily_pattern_model(_real_daily(participants=3, days=30))
    assert result["status"] == "insufficient_data"


def test_daily_model_learns_weekend_effect():
    result = train_daily_pattern_model(_real_daily(participants=12, days=40))

    assert result["status"] == "ok"
    assert 1.0 < result["weekend_minus_weekday_hours"] < 2.0


def test_synthetic_loader_reads_the_separate_schema():
    data = generate_synthetic(participants=30, seed=2)
    connection = sqlite3.connect(":memory:")
    connection.execute("ATTACH ':memory:' AS synthetic")
    connection.execute("CREATE TABLE synthetic.participants (synthetic_id, enrollment_date)")
    connection.execute(
        "CREATE TABLE synthetic.hourly_usage "
        "(synthetic_id, usage_date, hour, category, screen_minutes)"
    )
    connection.executemany(
        "INSERT INTO synthetic.participants VALUES (?, ?)",
        data.participants[["synthetic_id", "enrollment_date"]].astype(str).itertuples(index=False),
    )
    hourly = data.hourly_usage.assign(usage_date=data.hourly_usage["usage_date"].dt.date.astype(str))
    connection.executemany(
        "INSERT INTO synthetic.hourly_usage VALUES (?, ?, ?, ?, ?)",
        hourly[["synthetic_id", "usage_date", "hour", "category", "screen_minutes"]].itertuples(
            index=False
        ),
    )

    loaded = load_synthetic_hourly_usage(connection)

    assert set(loaded.hourly_usage["source"]) == {"synthetic"}
    assert loaded.hourly_usage["synthetic_id"].nunique() == 30
    assert len(loaded.hourly_usage) == len(hourly)


def test_time_of_day_reports_all_dayparts_and_addiction_types():
    result = learn_time_of_day_patterns(_synthetic_hourly(participants=300, seed=11))

    assert result["status"] == "ok"
    assert result["participants"] == 300
    assert list(result["dayparts"]) == list(DAYPARTS)
    shares = result["overall"]["daypart_shares"]
    assert set(shares) == set(DAYPARTS)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert result["overall"]["peak_daypart"] in DAYPARTS
    assert "profession" not in result["method"]["addiction_types"]
    assert sum(result["participants_by_primary_addiction_type"].values()) == 300


def test_gaming_addiction_type_has_more_gaming_minutes_than_other_types():
    by_type = learn_time_of_day_patterns(_synthetic_hourly(participants=300, seed=11))[
        "by_primary_addiction_type"
    ]

    gaming = by_type["gaming"]
    assert not gaming["suppressed"]
    other_gaming = [
        profile["category_minutes_per_day"]["gaming"]
        for name, profile in by_type.items()
        if name != "gaming" and not profile["suppressed"]
    ]
    assert gaming["category_minutes_per_day"]["gaming"] > max(other_gaming)


def test_small_groups_are_suppressed_instead_of_reported():
    hourly = _synthetic_hourly(participants=300, seed=4)
    few = hourly[hourly["synthetic_id"].isin(sorted(hourly["synthetic_id"].unique())[:3])]

    result = learn_time_of_day_patterns(few)

    assert result["overall"]["suppressed"] is True
    assert all(profile["suppressed"] for profile in result["by_primary_addiction_type"].values())
    assert "daypart_shares" not in result["overall"]


def test_time_of_day_rejects_real_rows():
    hourly = _synthetic_hourly(participants=40, seed=3).assign(source="real")
    with pytest.raises(ValueError, match="source=synthetic"):
        learn_time_of_day_patterns(hourly)


def test_category_hourly_profiles_do_not_mix_other_app_usage():
    rows = []
    for participant in range(5):
        for day in ("2026-01-05", "2026-01-06"):
            rows.append(
                {"synthetic_id": f"synthetic-{participant:06d}", "usage_date": day,
                 "hour": 20, "category": "gaming", "screen_minutes": 60.0, "source": "synthetic"}
            )
        rows.append(
            {"synthetic_id": f"synthetic-{participant:06d}", "usage_date": "2026-01-05",
             "hour": 10, "category": "stock_market", "screen_minutes": 30.0, "source": "synthetic"}
        )

    overall = learn_time_of_day_patterns(pd.DataFrame(rows))["overall"]
    categories = overall["category_hourly_minutes_per_day"]
    assert categories["stock_market"] == [15.0 if hour == 10 else 0.0 for hour in range(24)]
    assert categories["gaming"] == [60.0 if hour == 20 else 0.0 for hour in range(24)]
    for category, minutes in categories.items():
        assert sum(minutes) == pytest.approx(overall["category_minutes_per_day"][category])
    for hour in range(24):
        assert sum(minutes[hour] for minutes in categories.values()) == pytest.approx(
            overall["hourly_minutes_per_day"][hour]
        )
