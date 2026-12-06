# Live data and production-model readiness

## Current product boundary

Industrial OS Designer serves deterministic, preliminary steel re-rolling calculations. It does not serve the legacy TMT demand regressor and must not interpret demand forecasts as plant-capacity predictions. The API intentionally has no `/api/v1/predict` route.

The bundled TMT demand generator and the plant-capacity benchmark create synthetic data. They are useful for software and pipeline tests only. No measured customer demand, plant output, site capacity, production historian, ERP/POS, supplier, weather, or tariff feed is configured. No ML result is production-eligible.

The rolling calculation is screening-only. Its yields, stage sequence, rated capacity, availability, utilization, cost values, and energy inputs are user supplied and are not independently validated by a process engineer.

## Measured output evaluation contract

The validator in `scripts/validate_measured_outputs.py` and the authenticated project CSV endpoint check paired predictions and observed values for chronological-period and unseen-site holdouts. They report overall and per-site MAE, RMSE, MAPE, WAPE, bias, and R². They reject duplicate site/line/period records, invalid values, mixed units, missing provenance, and malformed split assignments.

Use the [measured-output data contract](MEASURED_OUTPUTS_CONTRACT.md) before preparing an export. Authenticated admins and engineers can submit a CSV to `POST /api/v1/projects/{project_id}/validation/evaluate`; the project is organization-scoped, the request is limited to 20 MiB and 100,000 rows, and the CSV is processed in memory rather than retained. An audit event records the content digest and result status, not the measured values. The endpoint does not connect to an ERP or historian, train a model, verify source authenticity, or replace qualified engineering review. A synthetic fixture is available to exercise the harness; it always remains blocked for production.

Production promotion of the legacy model is fail-closed. An evaluation must have measured source-backed data, at least three temporal holdout periods, at least two independent unseen sites, accepted per-site metrics against explicitly referenced tolerances, and dated engineering review evidence. The current legacy evaluation has none of those approvals and cannot be registered/promoted.

## Remaining data and engineering dependencies

- No vendor-specific ERP/POS or plant historian connector, read-only SFTP/API sync, sync cursor, automatic refresh, or tenant-scoped actuals store is configured. The CSV endpoint is a manual export/upload path, not a live system integration.
- No production demand actuals or plant observations are available in this repository. Do not relabel synthetic data as measured.
- No approved feature-to-source map, freshness SLA, timezone/unit mapping, correction policy, or data-retention agreement has been supplied.
- No route-specific engineering review record, approved assumptions, measured reconciliation tolerance, or source-backed operating envelope has been supplied.
- No production MLflow registry or production model alias is configured for the current Industrial OS service.

To proceed with a real evaluation, provide a permitted measured-data export, its field/unit definitions, site and period identifiers, the prediction/model version used for each row, and a qualified reviewer’s dated target/assumption review. Credentials must be supplied through the target platform's secret manager, never committed to this repository.
