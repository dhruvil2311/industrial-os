# Archived Model Card — Synthetic Demand Forecast

This legacy forecast is not served by or integrated with Industrial OS Designer. Its synthetic results do not establish real-world or plant-level performance.

## Model summary

A gradient-boosting regression pipeline predicts daily TMT demand in tons using product, region, price, inventory, order, weather and lagged demand signals.

## Intended use

- demand planning;
- procurement planning;
- sales capacity planning;
- inventory review.

## Not intended for

- direct autonomous purchase execution;
- financial credit decisions;
- safety-critical decisions;
- extrapolation far beyond the training population.

## Training data

The bundled dataset is synthetic. It is intended to demonstrate the system architecture and does not represent any actual customer, supplier or market dataset.

## Key assumptions

- historical lagged demand is available at scoring time;
- product and region values are known;
- price and inventory values are captured consistently;
- the future remains sufficiently similar to the historical operating regime.

## Known limitations

- synthetic data cannot establish real-world accuracy;
- weather is a weak proxy rather than a validated causal driver;
- a global regression model may underfit unusual SKU/region behavior;
- drift detection does not establish business impact by itself;
- no causal interpretation should be inferred from feature importance.

## Fairness / bias considerations

The demo does not contain protected-class data. Operational bias can still arise if certain regions or SKUs have sparse historical coverage. Production evaluation should therefore include segment-level sample counts and error metrics.

## Human oversight

Production model promotion should be reviewed by an ML/data owner before making high-impact operational decisions. The automated workflow is deliberately a trigger mechanism rather than a claim of fully autonomous governance.

## Production promotion gate

The legacy registry command now refuses registration/promotion unless its evaluation report records measured, source-backed data; at least three chronological holdout periods; at least two independent unseen sites; dated engineering review evidence; and explicit WAPE/bias acceptance criteria that pass overall and per site. The bundled synthetic evaluation does not satisfy this gate. This is a fail-closed software control, not a substitute for verifying source evidence or reviewer qualifications.

## Synthetic plant-capacity experiment (research only)

`scripts/benchmark_synthetic_plant_models.py` generates 12,000 synthetic rows and compares a mean baseline, linear regression, random forest, extra trees, and histogram gradient boosting on a random 25% holdout. The target is computed directly from a simplified capacity formula; no measured plant data is used. The original generated dataset and metrics are saved to `data/synthetic/plant_preengineering_benchmark.csv` and `reports/synthetic_plant_model_benchmark.json`.

Histogram gradient boosting had the lowest simulated holdout RMSE (4,697.57 t/year; MAE 2,996.77 t/year; R² 0.9928). This only shows how well it approximates the synthetic formula within the generated ranges. The deterministic calculation itself has zero error against those labels and remains preferable. This candidate is not saved, served, or used in production engineering calculations. Real deployment requires representative measured plant data, independent chronological/site-level validation, engineering review, and explicit acceptance criteria. The paired-output validation harness and its explicitly synthetic multisite fixture are documented in `docs/MEASURED_OUTPUTS_CONTRACT.md`.
