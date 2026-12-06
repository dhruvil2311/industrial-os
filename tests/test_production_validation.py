import pandas as pd
import pytest

from scripts.validate_measured_outputs import build_synthetic_fixture
from tmt_mlops.model.production_gate import production_blockers
from tmt_mlops.model.validation import evaluate_prediction_evidence


def test_synthetic_site_and_time_fixture_is_reported_but_blocked():
    report = evaluate_prediction_evidence(build_synthetic_fixture())

    assert report["rows"] == 66
    assert report["validation"]["temporal_holdout"]["periods"] == 6
    assert report["validation"]["temporal_holdout"]["sites"] == 3
    assert report["validation"]["site_holdout"]["sites"] == 2
    assert report["validation"]["site_holdout"]["independent"] is True
    assert report["production_eligible"] is False
    assert any("measured" in item.lower() for item in report["production_blockers"])


def test_validation_rejects_duplicate_rows_and_mixed_units():
    frame = build_synthetic_fixture()
    duplicate = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="Duplicate validation records"):
        evaluate_prediction_evidence(duplicate)

    frame.loc[0, "unit"] = "kg"
    with pytest.raises(ValueError, match="same unit"):
        evaluate_prediction_evidence(frame)


def test_production_gate_requires_measured_data_and_approved_evidence():
    incomplete = {
        "data_provenance": "synthetic_fixture",
        "validation": {
            "temporal_holdout": {
                "passed": True, "periods": 6,
                "metrics": {"wape_pct": 5.0, "absolute_bias_pct": 1.0},
            },
            "site_holdout": {
                "passed": True, "sites": 2, "independent": True,
                "metrics": {"wape_pct": 5.0, "absolute_bias_pct": 1.0},
            },
        },
        "engineering_review": {},
        "acceptance_criteria": {},
    }
    assert len(production_blockers(incomplete)) >= 3

    approved = {
        **incomplete,
        "data_provenance": "measured",
        "source_reference_coverage_pct": 100.0,
        "engineering_review": {
            "status": "approved",
            "reviewer": "qualified reviewer",
            "review_date": "2026-12-07",
            "evidence_reference": "review-record-1",
            "target_semantics": "Accepted output tonnes per calendar month",
        },
        "acceptance_criteria": {
            "passed": True,
            "reference": "approved tolerance sheet",
            "max_wape_pct": 8.0,
            "max_abs_bias_pct": 3.0,
        },
    }
    assert production_blockers(approved) == []
