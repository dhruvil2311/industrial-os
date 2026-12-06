"""Generate reproducible synthetic benchmarks without touching pipeline/model artifacts."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from scripts.benchmark_synthetic_plant_models import benchmark_models, build_plant_dataset
from tmt_mlops.data.generate import build_dataset
from tmt_mlops.model.factory import build_pipeline
from tmt_mlops.pipeline.transform import build_processed
from tmt_mlops.pipeline.validate import validate_dataframe
from tmt_mlops.utils.config import load_params


ROOT = Path(__file__).resolve().parents[1]
DEMAND_DATA_PATH = ROOT / "data" / "synthetic" / "tmt_demand_benchmark.csv"
PLANT_DATA_PATH = ROOT / "data" / "synthetic" / "plant_preengineering_benchmark_retest.csv"
REPORT_PATH = ROOT / "reports" / "synthetic_validation_suite.json"
SEEDS = (42, 2026, 20261207)
TARGET = "demand_tons"
FEATURES = [
    "sku", "region", "price_per_ton", "competitor_price_per_ton", "inventory_tons",
    "promotion", "holiday", "rainfall_mm", "temperature_c", "orders_count",
    "lag_1_demand_tons", "lag_7_demand_tons", "lag_28_demand_tons",
    "rolling_7_mean", "rolling_28_mean", "day_of_week", "day_of_month", "month", "is_month_end",
]
CATEGORICAL = ["sku", "region"]
NUMERIC = [feature for feature in FEATURES if feature not in CATEGORICAL]


def _metrics(actual: pd.Series, predicted: np.ndarray) -> dict[str, float]:
    actual_values = actual.to_numpy(dtype=float)
    absolute_error = np.abs(actual_values - predicted)
    return {
        "mae_tons": float(mean_absolute_error(actual_values, predicted)),
        "rmse_tons": float(mean_squared_error(actual_values, predicted) ** 0.5),
        "mape_pct": float(np.mean(absolute_error / np.abs(actual_values)) * 100),
        "wape_pct": float(np.sum(absolute_error) / np.sum(np.abs(actual_values)) * 100),
        "r2": float(r2_score(actual_values, predicted)),
    }


def _models(seed: int, params: dict) -> dict[str, object]:
    preprocessing = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL),
            ("num", "passthrough", NUMERIC),
        ],
        remainder="drop",
    )
    return {
        "mean_baseline": Pipeline([
            ("prep", preprocessing),
            ("model", DummyRegressor(strategy="mean")),
        ]),
        "linear_regression": Pipeline([
            ("prep", preprocessing),
            ("model", LinearRegression()),
        ]),
        "random_forest": Pipeline([
            ("prep", preprocessing),
            ("model", RandomForestRegressor(
                n_estimators=120, min_samples_leaf=2, n_jobs=-1, random_state=seed,
            )),
        ]),
        "extra_trees": Pipeline([
            ("prep", preprocessing),
            ("model", ExtraTreesRegressor(
                n_estimators=120, min_samples_leaf=2, n_jobs=-1, random_state=seed,
            )),
        ]),
        "hist_gradient_boosting": build_pipeline({
            **params,
            "model": {**params["model"], "random_state": seed},
        }),
    }


def _evaluate_demand_models() -> tuple[pd.DataFrame, dict]:
    params = load_params()
    split_results: list[dict] = []
    predictions: dict[tuple[int, str], tuple[pd.DataFrame, np.ndarray]] = {}
    generated_frames: list[pd.DataFrame] = []

    for seed in SEEDS:
        raw = build_dataset(seed=seed)
        validation = validate_dataframe(raw, params)
        if not validation.passed:
            raise ValueError(f"Synthetic demand data failed validation: {validation.errors}")

        dataset = raw.copy()
        dataset["synthetic_seed"] = seed
        dataset["data_provenance"] = "synthetic_demand_formula"
        generated_frames.append(dataset)

        train, test, _, _, _ = build_processed(raw)
        train_x, train_y = train[FEATURES], train[TARGET]
        test_x, test_y = test[FEATURES], test[TARGET]
        split_results.append({
            "seed": seed,
            "train_rows": len(train),
            "test_rows": len(test),
            "test_start": pd.Timestamp(test["date"].min()).date().isoformat(),
            "test_end": pd.Timestamp(test["date"].max()).date().isoformat(),
            "test_days": int(test["date"].nunique()),
            "data_validation": {
                "passed": validation.passed,
                "warnings": validation.warnings,
            },
        })

        for name, model in _models(seed, params).items():
            model.fit(train_x, train_y)
            predicted = model.predict(test_x)
            split_results[-1].setdefault("models", {})[name] = _metrics(test_y, predicted)
            predictions[(seed, name)] = (test, predicted)

        split_results[-1].setdefault("models", {})["lag_1_baseline"] = _metrics(
            test_y, test["lag_1_demand_tons"].to_numpy(dtype=float),
        )
        split_results[-1]["models"]["lag_7_baseline"] = _metrics(
            test_y, test["lag_7_demand_tons"].to_numpy(dtype=float),
        )

    all_data = pd.concat(generated_frames, ignore_index=True)
    DEMAND_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    all_data.to_csv(DEMAND_DATA_PATH, index=False)

    model_names = list(split_results[0]["models"])
    aggregates = []
    for name in model_names:
        metric_names = split_results[0]["models"][name]
        summary = {
            "model": name,
            "seeds": len(SEEDS),
            "metrics_mean": {},
            "metrics_std": {},
        }
        for metric in metric_names:
            values = np.asarray([split["models"][name][metric] for split in split_results])
            summary["metrics_mean"][metric] = float(values.mean())
            summary["metrics_std"][metric] = float(values.std())
        aggregates.append(summary)
    aggregates.sort(key=lambda result: result["metrics_mean"]["rmse_tons"])

    ml_candidates = [
        result for result in aggregates
        if result["model"] not in {"mean_baseline", "lag_1_baseline", "lag_7_baseline"}
    ]
    winner = ml_candidates[0]["model"]
    segment_results = []
    for seed in SEEDS:
        test, predicted = predictions[(seed, winner)]
        scored = test[["sku", "region", TARGET]].copy()
        scored["prediction"] = predicted
        for (sku, region), group in scored.groupby(["sku", "region"], sort=True):
            segment_results.append({
                "seed": seed,
                "sku": sku,
                "region": region,
                "rows": len(group),
                "metrics": _metrics(group[TARGET], group["prediction"].to_numpy(dtype=float)),
            })

    return all_data, {
        "dataset_rows": len(all_data),
        "dataset_path": str(DEMAND_DATA_PATH.relative_to(ROOT)),
        "row_count_per_seed": len(generated_frames[0]),
        "seeds": list(SEEDS),
        "target": TARGET,
        "features": FEATURES,
        "split_method": "chronological final 120 days; rolling one-step features",
        "rolling_feature_note": (
            "Each test row uses the previously observed demand for its lags. This estimates "
            "daily rolling reforecasting, not a 120-day fixed-origin forecast."
        ),
        "accuracy_note": (
            "Regression has no classification accuracy score. MAPE and WAPE are percentage "
            "errors; R2 describes explained variance. None estimates performance on real data."
        ),
        "seed_splits": split_results,
        "aggregated_results": aggregates,
        "best_ml_algorithm_on_synthetic_data": winner,
        "best_overall_method_on_synthetic_data": aggregates[0]["model"],
        "best_ml_segment_results": segment_results,
        "production_eligible": False,
        "limitations": [
            "All labels and features are generated by a demonstration formula with synthetic noise.",
            "The historical dataset contains no customer, ERP, POS, or measured factory observations.",
            "The test is a rolling one-step holdout, not a multi-week fixed-origin demand forecast.",
            "The legacy demand pipeline is disconnected from the current Industrial OS API.",
        ],
    }


def main() -> None:
    _, demand_report = _evaluate_demand_models()
    plant_frame = build_plant_dataset()
    PLANT_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    plant_frame.to_csv(PLANT_DATA_PATH, index=False)
    plant_report = benchmark_models(plant_frame)
    exact_formula_oracle = {
        "mae_t_per_year": 0.0,
        "rmse_t_per_year": 0.0,
        "mape_pct": 0.0,
        "wape_pct": 0.0,
        "r2": 1.0,
        "note": "Tautological check: this equation generated every synthetic target; not a learned model.",
    }
    report = {
        "report_type": "synthetic benchmark and software validation evidence",
        "production_model_change": False,
        "demand_forecasting": demand_report,
        "plant_capacity": {
            **plant_report,
            "dataset_path": str(PLANT_DATA_PATH.relative_to(ROOT)),
            "equation_oracle": exact_formula_oracle,
            "production_eligible": False,
        },
        "interpretation": [
            "Synthetic benchmark scores describe fit to generated formulas, not real-world accuracy.",
            "The current engineering product uses deterministic calculations and no ML algorithm.",
            "No candidate was trained, promoted, registered, or connected to production APIs.",
        ],
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "demand_dataset": str(DEMAND_DATA_PATH.relative_to(ROOT)),
        "plant_dataset": str(PLANT_DATA_PATH.relative_to(ROOT)),
        "report": str(REPORT_PATH.relative_to(ROOT)),
        "demand_winner": demand_report["best_ml_algorithm_on_synthetic_data"],
        "demand_results": demand_report["aggregated_results"],
        "plant_winner": plant_report["winner_on_synthetic_holdout"],
        "plant_results": plant_report["results"],
        "production_model_change": False,
    }, indent=2))


if __name__ == "__main__":
    main()
