"""Validate versioned predictions against site- and time-held-out measurements."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from tmt_mlops.model.validation import evaluate_prediction_evidence


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "data" / "synthetic" / "plant_multisite_period_fixture.csv"
REPORT_PATH = ROOT / "reports" / "plant_validation_readiness.json"


def build_synthetic_fixture(seed: int = 20261207) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    periods = pd.date_range("2024-01-01", periods=24, freq="MS")
    rows = []
    for site_index in range(5):
        site_id = f"SYN-SITE-{site_index + 1:02d}"
        split = "temporal_holdout" if site_index < 3 else "site_holdout"
        selected_periods = periods[-6:] if split == "temporal_holdout" else periods
        for period_index, period in enumerate(selected_periods):
            seasonal = 1 + 0.04 * np.sin(2 * np.pi * period.month / 12)
            simulated_output = (8000 + 500 * site_index) * seasonal
            error = rng.normal(0.005 * (site_index - 2), 0.045)
            rows.append({
                "site_id": site_id,
                "line_id": f"SYN-LINE-{site_index + 1:02d}",
                "period_start": period.date().isoformat(),
                "actual_value": round(float(simulated_output), 3),
                "predicted_value": round(float(simulated_output * (1 + error)), 3),
                "unit": "synthetic_tonnes_per_month",
                "data_provenance": "synthetic_fixture",
                "source_reference": f"synthetic-only-seed-{seed}",
                "validation_split": split,
            })
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    parser.add_argument("--review-record", type=Path)
    parser.add_argument("--generate-synthetic-fixture", action="store_true")
    args = parser.parse_args()

    if args.generate_synthetic_fixture:
        frame = build_synthetic_fixture()
        FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(FIXTURE_PATH, index=False)
        input_path = FIXTURE_PATH
    elif args.input:
        input_path = args.input.resolve()
        frame = pd.read_csv(input_path)
    else:
        parser.error("Pass --input for measured records or --generate-synthetic-fixture for a test fixture")

    review_record = {}
    if args.review_record:
        review_record = json.loads(args.review_record.read_text(encoding="utf-8"))
    report = evaluate_prediction_evidence(
        frame,
        engineering_review=review_record.get("engineering_review"),
        acceptance_criteria=review_record.get("acceptance_criteria"),
    )
    report["input_path"] = str(input_path)
    report["production_eligible"] = report["production_eligible"] and not args.generate_synthetic_fixture
    if args.generate_synthetic_fixture and "Synthetic test data cannot qualify for production." not in report["production_blockers"]:
        report["production_blockers"].append("Synthetic test data cannot qualify for production.")
        report["status"] = "blocked"

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "rows": report["rows"],
        "sites": report["sites"],
        "production_eligible": report["production_eligible"],
        "production_blockers": report["production_blockers"],
        "report": str(args.output),
    }, indent=2))


if __name__ == "__main__":
    main()
