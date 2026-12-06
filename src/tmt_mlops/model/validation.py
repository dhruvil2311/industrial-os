from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

from tmt_mlops.model.production_gate import production_blockers


REQUIRED_COLUMNS = {
    "site_id",
    "line_id",
    "period_start",
    "actual_value",
    "predicted_value",
    "unit",
    "data_provenance",
    "source_reference",
    "validation_split",
}
VALIDATION_SPLITS = {"temporal_holdout", "site_holdout"}


def _metrics(frame: pd.DataFrame) -> dict[str, float | int | None]:
    actual = frame["actual_value"].to_numpy(dtype=float)
    predicted = frame["predicted_value"].to_numpy(dtype=float)
    absolute_error = np.abs(actual - predicted)
    denominator = float(np.sum(np.abs(actual)))
    nonzero = np.abs(actual) > 1e-9
    return {
        "rows": int(len(frame)),
        "mae": float(mean_absolute_error(actual, predicted)),
        "rmse": float(mean_squared_error(actual, predicted) ** 0.5),
        "mape_pct": float(np.mean(absolute_error[nonzero] / np.abs(actual[nonzero])) * 100)
        if np.any(nonzero) else None,
        "wape_pct": float(np.sum(absolute_error) / denominator * 100) if denominator else None,
        "bias": float(np.mean(predicted - actual)),
        "absolute_bias_pct": float(abs(np.sum(predicted - actual)) / denominator * 100)
        if denominator else None,
        "r2": float(r2_score(actual, predicted)) if len(frame) > 1 else None,
    }


def _split_result(frame: pd.DataFrame, split_name: str) -> dict[str, Any]:
    selected = frame[frame["validation_split"] == split_name]
    grouped = [
        {
            "site_id": site_id,
            "metrics": _metrics(site_frame),
        }
        for site_id, site_frame in selected.groupby("site_id", sort=True)
    ]
    return {
        "rows": len(selected),
        "sites": int(selected["site_id"].nunique()),
        "periods": int(selected["period_start"].nunique()),
        "metrics": _metrics(selected) if len(selected) else None,
        "by_site": grouped,
    }


def evaluate_prediction_evidence(
    source: pd.DataFrame,
    engineering_review: dict | None = None,
    acceptance_criteria: dict | None = None,
) -> dict[str, Any]:
    missing = sorted(REQUIRED_COLUMNS - set(source.columns))
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")
    if source.empty:
        raise ValueError("Validation dataset must contain at least one row")

    frame = source.copy()
    for column in ("site_id", "line_id", "unit", "data_provenance", "source_reference", "validation_split"):
        frame[column] = frame[column].astype("string").str.strip()
        if frame[column].isna().any() or frame[column].eq("").any():
            raise ValueError(f"Column {column} contains empty values")
    unknown_splits = sorted(set(frame["validation_split"]) - VALIDATION_SPLITS)
    if unknown_splits:
        raise ValueError(f"Unsupported validation_split values: {', '.join(unknown_splits)}")
    if frame["unit"].nunique() != 1:
        raise ValueError("All actual and predicted values must use the same unit")

    frame["period_start"] = pd.to_datetime(frame["period_start"], errors="coerce", utc=True)
    if frame["period_start"].isna().any():
        raise ValueError("period_start contains invalid dates")
    for column in ("actual_value", "predicted_value"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        if frame[column].isna().any() or not np.isfinite(frame[column].to_numpy(dtype=float)).all():
            raise ValueError(f"Column {column} must contain finite numeric values")
    if (frame["actual_value"] < 0).any():
        raise ValueError("actual_value cannot be negative")

    row_key = ["validation_split", "site_id", "line_id", "period_start"]
    if frame.duplicated(row_key).any():
        raise ValueError(f"Duplicate validation records found for {', '.join(row_key)}")

    temporal = _split_result(frame, "temporal_holdout")
    site = _split_result(frame, "site_holdout")
    temporal_site_ids = set(frame.loc[frame["validation_split"] == "temporal_holdout", "site_id"])
    site_holdout_ids = set(frame.loc[frame["validation_split"] == "site_holdout", "site_id"])
    independent_sites = bool(temporal_site_ids and site_holdout_ids and temporal_site_ids.isdisjoint(site_holdout_ids))

    temporal["passed"] = temporal["sites"] >= 2 and temporal["periods"] >= 3
    site["independent"] = independent_sites
    site["passed"] = site["sites"] >= 2 and independent_sites

    review = engineering_review or {}
    criteria = acceptance_criteria or {}
    review_result = {
        "status": review.get("status", "pending"),
        "reviewer": review.get("reviewer", ""),
        "review_date": review.get("review_date", ""),
        "evidence_reference": review.get("evidence_reference", ""),
        "target_semantics": review.get("target_semantics", ""),
    }
    criteria_result = {
        "reference": criteria.get("reference", ""),
        "max_wape_pct": criteria.get("max_wape_pct"),
        "max_abs_bias_pct": criteria.get("max_abs_bias_pct"),
        "passed": False,
    }
    max_wape = criteria_result["max_wape_pct"]
    max_bias = criteria_result["max_abs_bias_pct"]
    if (
        type(max_wape) in {int, float}
        and type(max_bias) in {int, float}
        and all(np.isfinite(value) and value >= 0 for value in (max_wape, max_bias))
        and str(criteria_result["reference"]).strip()
    ):
        acceptance_passed = True
        for split in (temporal, site):
            metrics = split.get("metrics") or {}
            wape = metrics.get("wape_pct")
            bias = metrics.get("absolute_bias_pct")
            if wape is None or bias is None or wape > max_wape or bias > max_bias:
                acceptance_passed = False
            for site_result in split["by_site"]:
                site_metrics = site_result["metrics"]
                if (
                    site_metrics["wape_pct"] is None
                    or site_metrics["absolute_bias_pct"] is None
                    or site_metrics["wape_pct"] > max_wape
                    or site_metrics["absolute_bias_pct"] > max_bias
                ):
                    acceptance_passed = False
        criteria_result["passed"] = acceptance_passed

    report = {
        "rows": len(frame),
        "sites": int(frame["site_id"].nunique()),
        "lines": int(frame[["site_id", "line_id"]].drop_duplicates().shape[0]),
        "period_start": frame["period_start"].min().date().isoformat(),
        "period_end": frame["period_start"].max().date().isoformat(),
        "unit": frame["unit"].iloc[0],
        "data_provenance": (
            "measured" if set(frame["data_provenance"]) == {"measured"} else "synthetic_or_mixed"
        ),
        "source_reference_coverage_pct": float(frame["source_reference"].ne("").mean() * 100),
        "validation": {
            "temporal_holdout": temporal,
            "site_holdout": site,
        },
        "engineering_review": review_result,
        "acceptance_criteria": criteria_result,
    }
    report["production_blockers"] = production_blockers(report)
    report["production_eligible"] = not report["production_blockers"]
    report["status"] = "eligible" if report["production_eligible"] else "blocked"
    return report
