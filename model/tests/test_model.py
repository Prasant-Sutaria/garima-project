from __future__ import annotations

import pandas as pd
import pytest

from model_component.app_categories import category_for_package, classify_addiction, thresholds
from model_component.features import FEATURE_COLUMNS, build_feature_table
from model_component.synthetic import (
    RHYTHMS,
    add_synthetic_questionnaire_label,
    generate_synthetic,
    rhythm_profile,
)
from model_component.training import _time_holdout


def test_synthetic_generation_and_features_are_deterministic() -> None:
    first = generate_synthetic(participants=60, days_per_period=14, seed=7)
    second = generate_synthetic(participants=60, days_per_period=14, seed=7)

    pd.testing.assert_frame_equal(first.daily_usage, second.daily_usage)
    assert set(first.daily_usage["source"]) == {"synthetic"}
    assert first.daily_usage["synthetic_id"].nunique() == 60

    features = build_feature_table(first.daily_usage)
    assert len(features) == 120
    assert set(FEATURE_COLUMNS).issubset(features.columns)
    assert not {"age_band", "gender", "profession", "declared_interest", "registration_id"}.intersection(
        features.columns
    )
    assert {f"mean_minutes_{name}" for name in thresholds()}.issubset(features.columns)

    hourly = first.hourly_usage
    shares = hourly.groupby("hour")["screen_minutes"].sum().reindex(range(24), fill_value=0)
    shares /= shares.sum()
    assert shares.max() < 0.12
    assert shares.loc[0:5].sum() < 0.05
    assert (shares.loc[8:22] > 0.025).all()
    assert hourly.groupby(["synthetic_id", "usage_date", "hour"])["screen_minutes"].sum().max() <= 60

    stock = hourly[hourly["category"] == "stock_market"]
    weekday_stock = stock[stock["usage_date"].dt.day_of_week < 5]
    trading_minutes = weekday_stock.loc[weekday_stock["hour"].between(9, 15), "screen_minutes"].sum()
    assert trading_minutes / weekday_stock["screen_minutes"].sum() > 0.95
    daily_stock = stock.groupby("usage_date")["screen_minutes"].sum()
    assert daily_stock[daily_stock.index.day_of_week >= 5].mean() < (
        0.2 * daily_stock[daily_stock.index.day_of_week < 5].mean()
    )


def test_category_rhythms_spread_use_across_waking_hours() -> None:
    for day_types in RHYTHMS.values():
        for bumps in day_types.values():
            for shift in (-2.0, 0.0, 2.0):
                profile = rhythm_profile(bumps, shift)
                assert profile.sum() == pytest.approx(1.0)
                assert profile.max() < 0.23
                assert profile[:6].sum() < 0.16
                assert (profile >= 0.03).sum() >= 7

    gaming = rhythm_profile(RHYTHMS["gaming"]["weekday"])
    stock = rhythm_profile(RHYTHMS["stock_market"]["weekday"], business_hours=True)
    assert gaming[17:23].sum() > gaming[9:15].sum()
    assert stock[9:16].sum() > stock[17:23].sum()


@pytest.mark.parametrize("shift", [-2.0, 0.0, 2.0])
def test_stock_market_hours_stay_fixed_when_participant_rhythms_shift(shift: float) -> None:
    profile = rhythm_profile(RHYTHMS["stock_market"]["weekday"], shift, business_hours=True)
    assert profile[9:16].sum() > 0.95
    assert 9 <= profile.argmax() <= 15


def test_feature_builder_rejects_real_or_linkable_inputs() -> None:
    daily = generate_synthetic(participants=60).daily_usage

    real_source = daily.copy()
    real_source.loc[0, "source"] = "real"
    with pytest.raises(ValueError, match="source=synthetic"):
        build_feature_table(real_source)

    linkable = daily.assign(registration_id="P-123456")
    with pytest.raises(ValueError, match="forbidden"):
        build_feature_table(linkable)


def test_synthetic_label_and_time_holdout_are_explicit_and_grouped() -> None:
    daily = generate_synthetic(participants=100, seed=9).daily_usage
    features = build_feature_table(daily)
    labeled = add_synthetic_questionnaire_label(features, seed=11)

    assert set(labeled["source"]) == {"synthetic"}
    assert labeled["synthetic_questionnaire_score"].between(0, 100).all()
    assert set(labeled["synthetic_risk_label"].unique()).issubset({0, 1})
    assert set(labeled["synthetic_effect_scale"]) == {1.0}
    assert (labeled.groupby("synthetic_id").size() == 2).all()

    training, holdout, cutoff = _time_holdout(labeled, holdout_fraction=0.2)
    assert set(training["synthetic_id"]).isdisjoint(holdout["synthetic_id"])
    assert training["period_end"].max() < cutoff
    assert holdout["enrollment_date"].min() == cutoff


def test_classify_addiction_flags_categories_over_threshold() -> None:
    limits = thresholds()
    frame = pd.DataFrame(
        [
            {**{name: 0.0 for name in limits}, "gaming": limits["gaming"] * 2},
            {name: 0.0 for name in limits},
        ],
        index=["synthetic-000001", "synthetic-000002"],
    )

    result = classify_addiction(frame)

    assert result.loc["synthetic-000001", "primary_addiction_type"] == "gaming"
    assert result.loc["synthetic-000001", "flagged_categories"] == "gaming"
    assert result.loc["synthetic-000002", "primary_addiction_type"] == "none"
    assert result.loc["synthetic-000002", "flagged_category_count"] == 0


def test_app_packages_map_to_categories_and_unknown_apps_to_other() -> None:
    assert category_for_package("com.netflix.mediaclient") == "binge_watching"
    assert category_for_package("com.example.unlisted") == "other"
