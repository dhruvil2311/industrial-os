# Industrial OS Designer transformation report

## Repository audit

The previous repository was a single-service FastAPI demonstration with a static HTML forecasting page. It included synthetic sales-demand data, a scikit-learn model pipeline, MLflow registry helpers, batch/shadow inference, prediction audit tables, Prometheus inference metrics, drift monitoring, Airflow training DAGs, and Docker/Render deployment files, including the MLflow and Airflow services as default deployment components. It did not contain a reusable ERP connector, authentication/organization model, document extraction service, manufacturing process schema, or frontend build system.

## Removed from the running product

- Replaced the root page and all forecast-oriented product copy with a factory project workspace.
- Removed serving routes for demand prediction, batch prediction, shadow prediction, model controls, and forecast activity.
- Removed forecast model dependency from readiness checks; readiness now checks database availability.
- Replaced product OpenAPI title and description.

## Reused

- FastAPI application and middleware, SQLAlchemy sessions, PostgreSQL/SQLite URL support, system-event audit, request ID handling, Docker deployment entry point, Alembic, and existing CI structure. The default Docker Compose and Render definitions now start only the Industrial OS API and PostgreSQL; the image excludes legacy data/model assets and forecasting dependencies.
- Existing audit tables are retained. Revision `0002_factory_projects` is additive and does not drop or rewrite legacy records.

## Implemented

- Project records for existing and greenfield steel re-rolling studies, with input revision, route, status, calculation version, and an organization key. Calculation history retains immutable input/result snapshots and is visible in the workspace.
- Versioned steel re-rolling screening module: overall or ordered stage yields, stage material flow/losses, equipment-to-stage mapping, downstream-yield-adjusted bottleneck capacity, BOM-to-yield discrepancy checks, annual material and electricity costs, annual/monthly OPEX, unit cost only when required inputs are present, optional equipment CAPEX, working capital screening estimate, material/equipment schedules, and a preliminary architecture object. Each calculation stores an immutable input/output snapshot and increments the project input revision.
- Material source categories and explicit limitations accompany results. No benchmark prices or savings are fabricated.
- User-defined AS-IS / TO-BE comparisons use a saved baseline and entered alternatives. Comparisons require matching currency, accepted output, and capacity feasibility before annual OPEX savings are stated. Optional simple payback, annuity NPV, and undiscounted TCO use only the stated input boundary. Snapshots record the baseline input revision.
- Authenticated users can create immutable project draft revisions separate from calculation snapshots. Draft evidence records capture field path, value, unit, source type/reference/date, review state, reviewer, confidence and optional range. Verified values require a source and reviewer.
- Project organization ownership is constrained by a foreign key, and CI/Docker use Python 3.12 with Alembic applied before the production API starts.
- Organization-scoped equipment catalogue records carry route/stage applicability, capacity units, utilities, costs, price/technical sources and validation status. Records require source/date/currency for price and reviewer/source for engineer-reviewed status; no default vendor catalogue is seeded.
- Project-scoped energy studies accept monthly meter readings, progressive tariff slabs, demand/fixed/tax/power-factor charges, fuel consumption and calorific values, and utility quantities. Energy study revisions are retained independently. Missing tariff/cost classes keep cost unavailable.
- Project exports provide an editable Excel workbook with formulas for production, material balance, capacity, costs, CAPEX subtotal and working capital, plus a PDF screening report. When available, the latest versioned lifecycle study and line-level source ledger are included in both exports.
- Process catalog marks steel re-rolling as screening-supported and foundry, forging, and cement as research-stage.
- Browser workspace supports manufacturer/site intake profiles, project drafts, source evidence register, encrypted source uploads, malware scan state, text/table extraction and explicit candidate confirmation/rejection. Confirmed extracted values are added to a new evidence draft and never overwrite calculation inputs.
- The project draft can also hold an Industrial OS workflow map for spreadsheet imports, manual updates, native software records, proposed external feeds, and report outputs. It records accountable owners and update cadence, plus sourced one-time setup and annual operating costs. IT/OT recommendations and their entered component costs are included in that project-scoped revision. The first-year view adds entered machinery CAPEX, modeled annual process OPEX, OS setup and annual OS costs; it reports a partial subtotal or unavailable total when required values are missing. It does not claim a complete facility cost when land, buildings, installation or other project scope has not been entered.
- Project discovery now distinguishes actual customer-entered information from preliminary planning assumptions; the public synthetic demo remains separate. New/uncalculated project forms clear prior project inputs and do not preload material/equipment names. A versioned discovery form records existing systems, business processes, ownership, records, handoffs, approvals, update cadence, reported adequacy/pain points and evidence references. Its deterministic AS-IS map is source-labeled as unverified and identifies reported manual handoffs and missing owners/sources. The target capability planner derives only relevant modules from those reported processes and conservative KEEP/CONFIGURE/INTEGRATE/REVIEW candidates; candidates are not approved plans, product selections, quotes, live integrations, savings claims or investment recommendations.
- A one-click authenticated project package binds to saved draft, input, energy and lifecycle revisions. It generates a populated non-macro operating workbook, architecture JSON, record-level integration specifications, software-selection and ML-readiness reports, an implementation checklist, a PDF review summary and the existing engineering workbook/report when a calculation exists. Artifacts are AES-GCM encrypted, tenant-scoped, immutable and checksum-verified on download. The public demo offers a fixed synthetic package through the same generator; its requests do not send user-edited form values or uploaded CSV files.

## Workspace design contract

The page centers one factory project and one next action: enter plant-specific values, then calculate. Route support and screening limits remain visible before a user enters data. Inputs are grouped by production, material, equipment, utility and cost; unknown prices remain blank and prevent a complete cost claim. The result state shows capacity, bottleneck, mass-balance variance, cost completeness, and calculation boundaries. Empty project, service error, validation error, saved project, capacity gap, and calculated states are represented. Tables remain horizontally scrollable on narrow screens; the project rail becomes a horizontal in-page section navigator. No placeholder operating metrics or savings are displayed.

## Known limitations / not implemented

- Authentication and role enforcement cover project, scenario, export, document and organization-member routes. Browser auth uses HTTP-only cookies with CSRF validation; logout/password change/recovery revoke sessions; login throttling is database-backed; MFA, recovery codes and organization invitations are implemented. Verified-email delivery and production mail configuration remain external integration gates. Legacy pre-authentication projects remain in `local-workspace`.
- Deterministic alternatives now cover stage capacity shortfalls using active, engineer-reviewed organization catalogue records. Generation snapshots are versioned and bind to their source calculation/draft/energy revisions; generated candidates compare to their exact saved baseline. Energy, automation, integrated utility and clean-sheet greenfield alternatives are not generated. Operating-system package generation is synchronous and bounded; durable async generation, OCR/async document jobs, signed download URLs and retention policy are not implemented. The lifecycle ledger is category-gated and pre-tax/unlevered; it does not replace a full finance model. ML readiness is reported but no customer model is trained/validated; source-backed software selection, custom-app generation and ERP/OT integrations remain absent.
- Workbook formulas are authored from entered inputs and marked for recalculation by spreadsheet software. openpyxl does not calculate formulas, and a spreadsheet engine was unavailable to reconcile workbook outputs during this implementation. API result snapshots remain the authoritative values.
- The route-specific formula remains a screening calculation and has not been independently validated by steel-process engineers. Stage yield and loss categories are customer-entered and are not benchmarked. Detailed furnace energy, by-product flows, taxes, financing schedules, replacements and commissioning are outside the current calculation boundary; lifecycle inputs support human-entered screening only.
- Capacity alternatives change stage-mapped production equipment only. They are conditional unless sourced prices, operating cost, site/utility evidence, confirmed material supply and reviewed product quality are complete. The generator has not yet demonstrated two feasible alternatives on a complete customer project and is not an optimized factory blueprint.
- Fresh SQLite migration through `0018_operating_system_packages`, full pytest, Ruff and Python compilation passed. The Playwright browser smoke passed against an isolated Uvicorn/SQLite preview on port 8766, covering the synthetic demo, package generation/download, upload/prefill, measured-output evaluation, existing/greenfield calculation, exports, mobile width, viewer restrictions and the demo file-privacy boundary. Docker CLI may be present, but runtime availability must be checked separately; PostgreSQL server/client and LibreOffice/Excel were unavailable in the latest local run. Container runtime, PostgreSQL behavior and formula parity are therefore unverified.
- Bandit and pip-audit passed. The FastAPI/Starlette pins were upgraded after the dependency audit identified vulnerable Starlette versions.

## Data and code disposition

Legacy synthetic data, forecasting source files, model files, training/retraining scripts and MLflow/Airflow definitions remain on disk in the repository as historical artifacts. They are excluded from the served container and default deployment stack. They are disconnected from the served product and must not be used to make industrial claims. The schema's legacy prediction records are preserved. Their later physical deletion requires a retention decision and deployment cleanup, not an in-place destructive migration.

## Roadmap

1. Review the user-configured steel re-rolling stage sequence, yields and equipment topology with process engineers; add independently validated stage parameters and detailed furnace/energy balances with source/version records.
2. Complete controlled migration of legacy projects, signed/object-storage downloads, and durable asynchronous/OCR document processing.
3. Model each energy carrier, utility, labor, maintenance, complete technology stack, land/building and installation cost with clear unknowns and quote provenance.
4. Expand reviewed-catalogue alternatives to complete-route retrofit and greenfield design, then add sensitivity and uncertainty.
5. Validate workbook values using a spreadsheet calculation engine and extend the report into a reviewed engineering deliverable.
6. Expand candidate review into workflow-level approvals and add integrations in read-only modes.
7. Expand process routes only after process-specific engineering models and evidence are reviewed. Add ML only when suitable real operating data is available.
8. Remove the disconnected forecasting pipeline, data, models, DAGs and dependencies after historical retention and deployment references are resolved.

## Feature status matrix (implementation review)

The next delivery sequence and release gates are documented in [IMPLEMENTATION_PLAN_BUSINESS_A.md](IMPLEMENTATION_PLAN_BUSINESS_A.md).

| Capability | Status | Evidence / boundary |
|---|---|---|
| Project intake and persistence | Implemented, tested | Existing and greenfield steel re-rolling project modes; immutable draft and calculation revisions |
| Steel rolling calculation | Partially implemented, tested | User-entered aggregate or stage yield, material flow, mapped capacity, selected operating costs; not independently engineering-validated |
| Equipment knowledge/catalogue | Partially implemented | Organization-owned sourced records; no external manufacturer catalogue or compatibility-based selector |
| Energy and utilities | Partially implemented, tested | Monthly meter, slab tariff, demand/fixed charges, fuels/calorific input and utility costs; no solar/storage, emissions, process heat balance or meter reconciliation |
| Scenario generation and comparison | Partially implemented, tested | Deterministic stage-capacity candidates from engineer-reviewed catalogue items; immutable generation history and exact-baseline comparison; manual comparisons require recorded quality source/reviewer/date for savings. Other architecture domains remain unsupported |
| CAPEX/OPEX and lifecycle | Partially implemented, tested | Versioned lifecycle cost categories, declared completeness, sourced pricing, escalation, working-capital inputs, pre-tax cash-flow NPV/IRR/payback and 5/10-year TCO; excludes tax/financing schedules, replacement plans, sensitivity and engineering validation |
| Excel/PDF exports | Implemented, tested for generation | Downloadable workbook with formulas and preliminary PDF; workbook formula recalculation not independently verified |
| Document intake/extraction | Partially implemented | Encrypted upload, ClamAV scan/quarantine, PDF/XLSX/DOCX/CSV extraction, persisted candidate review, source evidence confirmation and same-project duplicate suppression; no OCR or durable async jobs |
| Authentication/organization/tenant isolation | Partially implemented | Organization registration, roles, cookie/CSRF and bearer API auth, token revocation, login throttling, member deactivation, MFA, recovery codes, password recovery, invitations and explicit-map legacy transfer; verified email delivery remains external |
| Industrial OS architecture and costing | Partially implemented | Versioned AS-IS discovery, process-derived capability requirements, conservative per-process action candidates, encrypted revision-bound ZIP packages with a populated master workbook, architecture/specification/report files, cost and implementation gates, and a fixed synthetic public demo; sourced vendor selection, custom applications, complete cost scope and live connections are not implemented |
| ML and industrial integrations | Readiness only | Package reports task-specific measured-data and validation gates; legacy demand forecasting remains disconnected, no industrial model is trained/validated, and no ERP/OT connector or machine control is implemented |

The browser journey is repeatable with `python scripts/browser_smoke.py --base-url http://127.0.0.1:8000` after installing the optional `browser` dependency and Playwright Chromium. Full run evidence and the outstanding acceptance criteria are maintained in [IMPLEMENTATION_PLAN_BUSINESS_A.md](IMPLEMENTATION_PLAN_BUSINESS_A.md).
