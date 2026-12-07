# Industrial OS Designer

Industrial OS Designer is a project-centric factory architecture and techno-economic screening workspace. The application currently implements project intake and a deterministic first-pass steel re-rolling calculation. It is not a construction-ready design package, vendor quote, or validated engineering recommendation.

## Live preview

Try the [Industrial OS demo](https://industrial-os-designer.onrender.com). The free deployment is a demo preview: organization registration and document uploads are disabled, and the service may take up to a minute to wake after inactivity. Use the sample walkthrough, not real customer data.

## Current capabilities

- Create an existing-factory or greenfield project.
- Save projects and calculation inputs in PostgreSQL or local SQLite.
- Screen accepted output, ordered stage yields and losses, equipment mapped to stages, downstream-adjusted capacity, and bottlenecks.
- Calculate cost components only from entered inputs; missing material prices or electricity tariffs keep total operating cost and unit cost unavailable.
- Track material evidence categories, explicit reporting currency, calculation version, input revision, and immutable calculation snapshots.
- Compare user-defined AS-IS / TO-BE steel re-rolling cases at equal accepted output and currency; withhold savings when capacity or cost completeness is insufficient. Optional simple payback, NPV, and screening TCO use entered investment, horizon, and discount assumptions.
- Download a formula-driven Excel workbook and a preliminary PDF report from a saved calculation; saved scenario comparisons can be included.
- Authenticate with an organization account. Admins can add engineer or viewer members; project reads, calculations, comparisons, and exports are scoped to the user's organization and role.
- Keep source-aware project drafts and revisioned evidence separate from calculation history.
- Maintain an organization-owned, source-aware equipment catalogue without fictitious vendor defaults.
- Record monthly electricity readings, progressive tariff slabs, demand/fixed charges, fuel heat content and other utility quantities in versioned energy studies; incomplete cost inputs remain unavailable.
- Browse route support status. Foundry, forging and cement are clearly research-stage and cannot be calculated.
- Submit a paired-output CSV for organization-scoped multi-site and multi-period evaluation. The API reports per-site metrics and promotion blockers without retaining input rows or claiming engineering approval.

## Local startup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
pip install -e .
uvicorn tmt_mlops.api.main:app --reload
```

Open `http://127.0.0.1:8000/`. API reference is at `/docs`. The route API is `/api/v1/processes`; projects are managed at `/api/v1/projects`.

For a database, configure `DATABASE_URL`. Set a unique `AUTH_SECRET` (at least 32 characters in production). Additive Alembic revisions `0002_factory_projects` through `0018_operating_system_packages` add project storage, immutable calculation/scenario/draft/energy/lifecycle snapshots, organization accounts, equipment catalogue, ownership constraints, encrypted source documents, extraction review, account security, recovery/MFA/invitations, persistent sign-in throttling, and encrypted operating-system packages while leaving former audit tables intact. Legacy ownership transfers require the reviewed explicit map described in [deployment notes](docs/DEPLOYMENT.md).

## Engineering boundary

The steel re-rolling module is a screening model, not a detailed process simulation. It uses user-entered yield, material ratios, rates, availability, utilization and cost values. No local tariffs, machinery prices, process benchmarks, or savings are fabricated. The current capacity model is the minimum entered stage capacity adjusted by availability, scheduled operating hours and utilization. The stage sequence and yields are user-entered and not engineer-validated. Capacity does not yet model changeovers, stage buffers, product mix, furnace thermal balance, quality grade constraints, inventory changes, financing, tax, installation, land, buildings, or working capital by individual inventory classes.

Engineering calculations are deterministic and use explicit project inputs; no machine-learning model generates engineering results. The offline [synthetic plant benchmark](scripts/benchmark_synthetic_plant_models.py) compares regressors against simulator-generated output only; its winning model is not connected to the product because this cannot establish real-plant accuracy. PDF/CSV/XLSX documents can offer exact-label numeric field suggestions for human review; suggestions stay unverified until explicitly confirmed into the evidence register, and only then may prefill a design input. OCR and automatic approval are not enabled. Uploads remain quarantined until a configured ClamAV scan passes. Vendor quote handling and comprehensive lifecycle finance are implemented only to the screening boundaries documented in the implementation plan. MFA, password recovery and organization invitations exist without external email delivery. Production industrial integrations and machine control remain unimplemented.

For model release safety, the legacy demand registry now fails closed unless evaluation evidence includes measured source-backed data, temporal and independent site holdouts, explicit per-site WAPE/bias criteria, and dated engineering review. The paired-output validation contract is in [docs/MEASURED_OUTPUTS_CONTRACT.md](docs/MEASURED_OUTPUTS_CONTRACT.md); its generated multisite fixture is test-only and cannot qualify for production. The legacy demand pipeline remains separate from the Industrial OS engineering calculations. See [free deployment notes](docs/FREE_DEPLOYMENT.md) for a no-monthly-charge OCI staging option and its availability limitations.

## Legacy forecasting components

The repository retains a separate legacy demand-forecasting pipeline and synthetic benchmark assets. They are not served by the Industrial OS API and do not generate its engineering results. Their synthetic scores are not evidence of real-world plant performance.

## Verification

Run `pytest` and `ruff check src tests`. These checks cover software behavior only; they do not validate an industrial design. See [the implementation plan](docs/IMPLEMENTATION_PLAN.md) for workstream status and [deployment notes](docs/DEPLOYMENT.md) for deployment requirements.

Excel formulas are set to recalculate on open. A spreadsheet engine was unavailable to independently recalculate and reconcile the workbook; API snapshots remain authoritative. The scenario financial outputs are screening metrics, not full lifecycle finance.
