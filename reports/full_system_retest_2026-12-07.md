# Full-system retest and synthetic model benchmark

**Run date:** 2026-12-07
**Scope:** Synthetic model experiments plus local software/API/browser verification.
**Production model changes:** None.

## Executive summary

- The full Python test suite passed: **42 passed**. Ruff passed, the browser workflow passed, and the complete Alembic chain reached revision `0017` on a temporary SQLite database.
- On the generated demand data, **HistGradientBoostingRegressor** had the lowest mean RMSE and WAPE among the tested ML models: MAE **9.63 t/day**, RMSE **12.01 t/day**, MAPE **11.64%**, WAPE **8.92%**, and R² **0.918**.
- On the generated plant-capacity data, histogram gradient boosting also ranked first: MAE **2,996.77 t/year**, RMSE **4,697.57 t/year**, MAPE **4.76%**, WAPE **4.13%**, and R² **0.993**.
- These are **synthetic-formula benchmark scores, not real-world accuracy**. The plant target is produced by a deterministic equation that the product can calculate directly; its exact-equation oracle has zero error by construction.
- The current Industrial OS product does **not** serve an ML model. Its steel re-rolling result is deterministic screening. The legacy TMT demand model is disconnected from the product API. **Do not promote either synthetic benchmark winner for production use.**

## Generated datasets and reproducibility

| Dataset | Rows | Provenance | Split / purpose |
|---|---:|---|---|
| [tmt_demand_benchmark.csv](../data/synthetic/tmt_demand_benchmark.csv) | 52,596 (17,532 × 3 seeds) | `synthetic_demand_formula` | Three generated seeds; each uses a chronological final-120-day holdout |
| [plant_preengineering_benchmark_retest.csv](../data/synthetic/plant_preengineering_benchmark_retest.csv) | 12,000 | `synthetic_capacity_formula` | Random 75/25 in-distribution holdout |

The demand generator covers four SKUs, three regions, and daily dates from 2022-01-01 through 2025-12-31. The benchmark checks the input schema/distributions and the generated CSV has no blank cells. The plant dataset uses feed rate, bottleneck rate, operating calendar, availability, utilization, and yield to calculate its target.

Re-run with:

```powershell
.\.venv312\Scripts\python.exe -m scripts.run_synthetic_validation_suite
```

The command regenerates the machine-readable summary locally; generated JSON reports are excluded from Git. Existing datasets and evaluation/model artifacts were not overwritten.

## Demand model comparison

Metrics below are means across three generator seeds. The test has **15,756 training rows and 1,440 test rows per seed**, covering 120 dates and all 12 SKU/region combinations.

| Method | MAE (t/day) | RMSE (t/day) | MAPE | WAPE | R² |
|---|---:|---:|---:|---:|---:|
| HistGradientBoosting (current legacy pipeline) | 9.63 | 12.01 | 11.64% | **8.92%** | **0.918** |
| Extra Trees | 9.92 | 12.46 | 11.92% | 9.19% | 0.911 |
| Random Forest | 10.28 | 12.89 | 12.33% | 9.52% | 0.905 |
| Linear Regression | 11.03 | 13.83 | 12.87% | 10.22% | 0.891 |
| Lag-7 baseline | 18.59 | 23.62 | 21.29% | 17.22% | 0.681 |
| Lag-1 baseline | 26.40 | 34.41 | 30.68% | 24.45% | 0.324 |
| Training-mean baseline | 35.21 | 42.58 | 49.48% | 32.61% | -0.035 |

For the demand experiment, the best model’s WAPE ranged from **6.21%** (TMT_16MM / Mumbai) to **13.49%** (TMT_8MM / Thane), averaged over the three seeds. This shows segment variation even inside the simulator.

## Plant-capacity model comparison

The generated target is accepted annual output from a formula. The benchmark uses an in-distribution random split of 9,000 training and 3,000 test rows.

| Method | MAE (t/year) | RMSE (t/year) | MAPE | WAPE | R² |
|---|---:|---:|---:|---:|---:|
| HistGradientBoosting | 2,996.77 | 4,697.57 | 4.76% | **4.13%** | **0.993** |
| Extra Trees | 4,171.11 | 6,559.01 | 6.36% | 5.75% | 0.986 |
| Random Forest | 5,251.62 | 8,386.89 | 7.72% | 7.24% | 0.977 |
| Linear Regression | 20,365.55 | 27,609.73 | 49.17% | 28.09% | 0.750 |
| Mean baseline | 41,775.86 | 55,227.87 | 102.53% | 57.62% | -0.001 |
| Exact generating equation (oracle) | 0.00 | 0.00 | 0.00% | 0.00% | 1.000 |

The equation oracle is not a learned candidate or independent validation: it restates the rule used to create every label. It confirms the dataset and equation agree; it does not validate the equation against a real plant.

## What “accuracy” means here

These are regression tasks, so classification accuracy is not applicable. **WAPE is the reported percentage error** (lower is better); its complement for demand is 91.08%, but that is only `100% - WAPE`, not a validated accuracy score. R² measures explained variance and is not an accuracy percentage. None of these metrics estimates performance on customer or plant data.

## Software retest evidence

| Check | Result |
|---|---|
| Python tests (`pytest`) | **42 passed**, 4 deprecation warnings |
| Ruff (`src tests scripts dags`) | **Passed** |
| Browser end-to-end | **Passed**: registration, password validation, existing and greenfield projects, calculation, large CSV/XLSX upload, scenario generation/comparison, Excel/PDF downloads, mobile-width overflow check, member role permissions, logout/login |
| Database migrations | **Passed**: isolated temporary SQLite upgraded through `0017_account_recovery_mfa_invitations` |
| API readiness | **HTTP 200** at the isolated preview on `127.0.0.1:8765` |
| Production infrastructure | **Not verified**: no production PostgreSQL/deployment rollout was performed |

The four test warnings are dependency deprecations (Starlette/httpx, AnyIO portal alias, and SQLAlchemy's `datetime.utcnow()` use); they did not fail the suite. The preview service uses an isolated temporary database, not the configured production database.

## Analysis: what is still missing

### Critical before any production ML claim

1. **Real labeled data:** no customer demand history, actual accepted production, site measurements, or independently measured outcomes were used. Collect a governed, representative dataset with units, timestamps, site/line identity, product mix, downtime, and verified target values.
2. **Independent validation:** use rolling-origin backtests across multiple periods and sites, prevent site/time leakage, document acceptance thresholds, and compare against operational baselines. Current demand tests are rolling one-step reforecasts: later test rows use newly observed actual lags. This is not a fixed-origin 120-day forecast.
3. **Demand feature availability:** price, inventory, order count, and weather are simulator values. A real forecast needs a documented source and freshness/availability contract for every feature at the forecast timestamp.
4. **Engineering validation:** the factory calculator is explicitly a screening model; stage yields, capacity assumptions, thermal/energy balance, product quality constraints, and equipment compatibility need qualified plant-engineer review and measured-site reconciliation.
5. **No production model selection:** both synthetic winners must remain research-only. The main Industrial OS API intentionally returns 404 for the retired `/api/v1/predict` route and does not use either benchmark model.

### Product and operational gaps

- Configure and verify real ERP/POS, plant historian/meter, supplier-price, and weather data connectors; add source lineage, freshness alerts, correction handling, and actual-vs-forecast evaluation.
- Add multi-horizon prediction intervals, bias/residual review, segment minimum-sample rules, drift tied to business impact, model approval/rollback, and a real registry/deployment integration only after data qualification.
- The browser journey exercises document upload and the scan gate, but does not establish that a production ClamAV service is configured and returning clean/infected verdicts. Verify that integration with a dedicated scanner environment before accepting uploads operationally.
- PostgreSQL, container deployment, production secrets/key rotation, outbound email delivery, backups/retention, and production monitoring were not exercised in this local retest.
- Reconcile stale statements in `docs/ARCHITECTURE_DECISIONS.md` and `docs/LIVE_DATA_READINESS.md` that describe identity/tenant controls as absent; current code and tests include organization auth and tenant-scoped project routes.
- The test suite has deprecation warnings that should be resolved before dependency upgrades remove the deprecated APIs.

## Bottom line

**Best synthetic demand algorithm:** HistGradientBoosting (WAPE 8.92%, R² 0.918).
**Best synthetic plant surrogate:** HistGradientBoosting (WAPE 4.13%, R² 0.993), while the exact deterministic formula is preferable and scores zero error by construction.
**Production accuracy:** unknown; no representative real-world labels are available.
**Current product state:** software workflow passed locally; engineering validity and production integrations remain gated on measured data, qualified review, and deployment testing.
