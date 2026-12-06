from __future__ import annotations

import math


def production_blockers(evaluation: dict) -> list[str]:
    blockers: list[str] = []
    if evaluation.get("data_provenance") != "measured":
        blockers.append("Evaluation data provenance must be measured and source-backed.")
    source_coverage = evaluation.get("source_reference_coverage_pct")
    if type(source_coverage) not in {int, float} or not math.isfinite(source_coverage) or source_coverage < 100:
        blockers.append("Every evaluation row must have a source reference.")

    validation = evaluation.get("validation")
    if not isinstance(validation, dict):
        validation = {}
    temporal = validation.get("temporal_holdout")
    if not isinstance(temporal, dict) or temporal.get("passed") is not True:
        blockers.append("Independent chronological holdout validation has not passed.")
    elif type(temporal.get("periods")) is not int or temporal["periods"] < 3:
        blockers.append("Temporal holdout must cover at least three distinct periods.")

    site = validation.get("site_holdout")
    if not isinstance(site, dict) or site.get("passed") is not True:
        blockers.append("Independent unseen-site holdout validation has not passed.")
    elif type(site.get("sites")) is not int or site["sites"] < 2 or site.get("independent") is not True:
        blockers.append("Site holdout must cover at least two independent unseen sites.")

    review = evaluation.get("engineering_review")
    if not isinstance(review, dict):
        review = {}
    if (
        review.get("status") != "approved"
        or not str(review.get("reviewer", "")).strip()
        or not str(review.get("evidence_reference", "")).strip()
        or not str(review.get("review_date", "")).strip()
        or not str(review.get("target_semantics", "")).strip()
    ):
        blockers.append("Qualified engineering review with dated evidence is required.")

    criteria = evaluation.get("acceptance_criteria")
    if not isinstance(criteria, dict):
        criteria = {}
    max_wape = criteria.get("max_wape_pct")
    max_bias = criteria.get("max_abs_bias_pct")
    if (
        type(max_wape) not in {int, float}
        or not math.isfinite(max_wape)
        or type(max_bias) not in {int, float}
        or not math.isfinite(max_bias)
        or criteria.get("passed") is not True
        or not str(criteria.get("reference", "")).strip()
    ):
        blockers.append("Explicit, referenced acceptance criteria have not passed.")
    else:
        for split_name in ("temporal_holdout", "site_holdout"):
            split = validation.get(split_name)
            metrics = split.get("metrics") if isinstance(split, dict) else None
            if not isinstance(metrics, dict):
                blockers.append(f"{split_name} is missing reportable acceptance metrics.")
                continue
            wape = metrics.get("wape_pct")
            bias = metrics.get("absolute_bias_pct")
            if type(wape) not in {int, float} or not math.isfinite(wape) or wape > max_wape:
                blockers.append(f"{split_name} WAPE exceeds or does not meet the approved threshold.")
            if type(bias) not in {int, float} or not math.isfinite(bias) or bias > max_bias:
                blockers.append(f"{split_name} absolute bias exceeds or does not meet the approved threshold.")
    return blockers
