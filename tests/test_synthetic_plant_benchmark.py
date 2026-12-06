import pandas as pd
import pytest

from scripts.benchmark_synthetic_plant_models import (
    TARGET,
    benchmark_models,
    build_plant_dataset,
)


def test_synthetic_plant_dataset_is_reproducible_and_formula_labeled():
    first = build_plant_dataset(rows=40, seed=7)
    second = build_plant_dataset(rows=40, seed=7)

    pd.testing.assert_frame_equal(first, second)
    expected = (
        min(first.loc[0, "feed_rate_tph"], first.loc[0, "bottleneck_rate_tph"])
        * first.loc[0, "operating_days"]
        * first.loc[0, "shifts_per_day"]
        * first.loc[0, "hours_per_shift"]
        * first.loc[0, "availability"]
        * first.loc[0, "utilization"]
        * first.loc[0, "yield_fraction"]
    )
    assert first.loc[0, TARGET] == pytest.approx(expected)
    assert set(first["data_provenance"]) == {"synthetic_capacity_formula"}


def test_benchmark_marks_synthetic_winner_ineligible_for_product_use():
    report = benchmark_models(build_plant_dataset(rows=80, seed=11))

    assert report["dataset_rows"] == 80
    assert report["train_rows"] == 60
    assert report["test_rows"] == 20
    assert report["winner_on_synthetic_holdout"] in {
        result["model"] for result in report["results"]
    }
    assert report["production_eligible"] is False
    assert "not measured plant output" in report["limitations"][0]
