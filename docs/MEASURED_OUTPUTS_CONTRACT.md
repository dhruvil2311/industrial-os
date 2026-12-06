# Measured-output validation contract

## Purpose and boundary

This contract evaluates already-produced predictions against observed outcomes. It supports software QA and future evidence collection; it is not an ERP connector, model-training pipeline, or engineering approval. Current generated fixtures are synthetic and cannot establish production accuracy.

## CSV columns

One record represents one site, line, target period, model prediction, and validation split.

| Column | Meaning |
|---|---|
| `site_id` | Stable, non-empty site identifier |
| `line_id` | Stable, non-empty line/asset identifier |
| `period_start` | ISO date for the observed target period |
| `actual_value` | Observed value for the explicitly agreed target |
| `predicted_value` | Prediction produced before that observation was available |
| `unit` | Unit shared by actual and predicted values (for example `tonnes/month`) |
| `data_provenance` | Exactly `measured` for source-backed production evidence; generated fixtures use a synthetic label |
| `source_reference` | Export, historian, report, or record reference; never a secret |
| `validation_split` | `temporal_holdout` or `site_holdout` |

Records must be unique by `(validation_split, site_id, line_id, period_start)`. The temporal holdout must cover at least three distinct periods and at least two known sites. The site holdout must contain at least two sites disjoint from the temporal-holdout site set. These are minimum structural checks, not sufficient sample sizes for all plants or routes.

Predictions must use the same target definition and unit as actuals. The validation owner must ensure each prediction was generated without using the target period's actual value or any later information.

## Engineering review record

Pass a JSON file using `--review-record` with this structure:

```json
{
  "engineering_review": {
    "status": "approved",
    "reviewer": "qualified reviewer identity",
    "review_date": "YYYY-MM-DD",
    "evidence_reference": "review record or approved source",
    "target_semantics": "exact definition of the measured/predicted target"
  },
  "acceptance_criteria": {
    "reference": "approved acceptance-criteria record",
    "max_wape_pct": 10.0,
    "max_abs_bias_pct": 3.0
  }
}
```

The reviewer must approve target equivalence, units, data provenance, site/time split integrity, route assumptions, and the tolerances. The JSON is an evidence pointer, not a cryptographic signature or identity system; release owners must verify it independently.

## Run

For an authenticated, project-scoped evaluation in the web application, choose a CSV in the project's **Measured output evaluation** panel. The endpoint is `POST /api/v1/projects/{project_id}/validation/evaluate`, accepts raw CSV bytes, and is limited to 20 MiB and 100,000 rows. It requires the project to belong to the caller's organization and the caller to be an admin or engineer. It processes the file in memory and does not retain the rows; its audit event stores the input digest, row count, project, user, and status. Because the endpoint does not accept review claims, its response cannot approve production promotion.

Exercise the validator with generated, explicitly synthetic records:

```powershell
python scripts/validate_measured_outputs.py --generate-synthetic-fixture
```

Evaluate an approved, measured export:

```powershell
python scripts/validate_measured_outputs.py `
  --input path\to\measured_predictions.csv `
  --review-record path\to\verified-review.json `
  --output reports\measured-output-validation.json
```

The report includes aggregate and per-site metrics, split coverage, data provenance, review state, acceptance checks, and explicit production blockers. Synthetic input always remains ineligible, even if its numerical metrics are excellent.
