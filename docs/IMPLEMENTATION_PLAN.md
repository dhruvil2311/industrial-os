# Industrial OS implementation plan

## Objective and delivery rule

Complete Industrial OS Designer as a project-centric factory design and investment decision product. Steel re-rolling remains the first supported route and must be distinguished from integrated steelmaking. Existing and greenfield studies use shared, versioned inputs and deterministic calculations. AI may assist with intake and explanations, but engineering values and financial results come from recorded inputs and calculation services.

A capability is supported only when its calculations, provenance, persistence, authorization, interface states and acceptance tests pass. Unknown values remain unknown. External prices and engineering parameters require a source, date, geography and validation status. No benchmark, savings claim or engineering approval is fabricated.

## Current baseline

Implemented: project intake and calculation history; preliminary steel re-rolling mass/yield/capacity and selected cost screening; user-defined and generated alternatives with quality-evidence gates; immutable scenario-generation revisions; lifecycle snapshots with category completeness, working capital, cash flows, NPV/IRR/payback/TCO and break-even inputs; versioned energy studies; encrypted document uploads with scan quarantine, extraction review and duplicate-upload idempotency; browser workspace; organization/project scoping; password recovery, MFA, invitations, member roles/removal/ownership transfer and IT/OT architecture generation; versioned, AES-GCM-encrypted operating-system review packages generated from saved discovery. Migration head is `0018_operating_system_packages`. CI and Docker target Python 3.12 and the container applies Alembic migrations before serving.

Still partial or absent: independently validated route engineering; a complete route template and greenfield clean-sheet design; alternatives beyond stage capacity; energy, utility and IT/OT configuration alternatives; a source-backed software catalogue and product selection; custom-application generation; authorized live connectors; durable async document workers, OCR/images and external mail delivery; complete tax/debt/replacement/sensitivity optimization and independent financial review; PostgreSQL/Docker runtime verification and spreadsheet formula parity. The generated package provides a populated master workbook, target capability review, record-level integration specifications, implementation checklist, cost-scope gates and ML readiness report; it does not configure or deploy software, activate integrations, or train a customer model. Password change, IP/account login throttling, token revocation, member deactivation and the dry-run-first explicit-map legacy transfer command are implemented. Legacy projects remain in `local-workspace` until a reviewed map is applied. All financial metrics remain screening results. Excel formulas have not been recalculated by a spreadsheet engine.

| Workstream | Status | Implemented now | Remaining gate |
|---|---|---|---|
| 0. Runtime and contracts | Implemented but not fully tested | Python 3.12 runtime, Alembic production startup and immutable drafts/calculations/scenario generations/OS packages through migration 0018 | PostgreSQL upgrade/restore validation and versioned export artifact parity |
| 1. Identity and tenancy | Implemented but not fully tested | Organization-scoped project/document APIs, role checks, cookie+CSRF auth, logout/password-change/recovery revocation, account/IP throttling, member deactivation/role/removal/ownership transfer, MFA setup, recovery codes and invitations | Mail delivery, verified email, secret rotation and independent cross-tenant acceptance review |
| 2. Intake and documents | Implemented but not fully tested | Manufacturer/site profile, source register, encrypted upload, ClamAV quarantine, PDF/XLSX/DOCX/CSV candidates, human review, duplicate de-duplication and synchronous retry | Durable async worker/OCR images, signed downloads, retention policy and field-level extraction confirmation |
| 3. Equipment catalogue | Partially complete | Organization-owned sourced record CRUD/search and workspace | Shared technical catalogue, technical compatibility rules, and validated equipment selection |
| 4. Steel re-rolling engineering | Screening only | User-entered stage yields/loss, material flow, bottleneck capacity and explicit limitations | Independent process-engineer review, quality/grade constraints, rework/parallel-line topology and approved balance tolerance |
| 5. Energy and utilities | Partially complete | Monthly meter readings, tariff slabs/charges, fuel energy inputs, utility cost lines and source-completeness flags | Meter-to-bill reconciliation, heat balance, solar/storage, emissions, expanded utility architecture and engineering review |
| 6. Lifecycle economics | Partially implemented | Versioned cost ledger, completeness, working capital, escalation, revenue, annual cash flows, pre-tax NPV/IRR/payback/TCO, tax/financing/replacement inputs and break-even/sensitivity fields | Independent financial fixtures/review and complete range/debt/depreciation schedules |
| 7. Factory architecture and alternatives | Partially implemented | Deterministic reviewed-catalogue stage-capacity additions/replacements; budget/evidence gates; immutable scenario generations; versioned AS-IS map; target capability modules with conservative per-process actions | Greenfield clean-sheet design; complete target-OS module/product compatibility; sourced software alternatives; energy, utility, automation and combined alternatives; richer downstream/material/site constraints; multiple feasible alternatives across complete evidence |
| 8. Automation, IT/OT, AI and ML | Partially implemented | Preliminary IT/OT architecture; read-only boundary; integration specifications from reported handoffs; explicit provenance; generated ML readiness gates that do not claim synthetic accuracy; legacy ML remains disconnected | Sourced software/connector catalogues, field-level mappings, authorized connection workspace, actual compatible-product selection, custom application implementation, real route-specific training/evaluation data and human approval |
| 9. Deliverables and review | Partially implemented | Immutable encrypted operating-system ZIPs bind to draft/input/energy/lifecycle revisions; generated master workbook, architecture JSON, integration/software/ML reports and PDF; matching engineering XLSX/PDF included when available; public demo has a fixed synthetic package | Spreadsheet-engine parity, durable async generation/retry, approval states, full route-specific departmental workbook suite and customer-environment deployment verification |
| 10. Production assurance | Partially complete | SQLite Alembic chain through 0018, Compose config parsing, secrets, scanner volume and persistent throttling | PostgreSQL CI/restore drill, container runtime, production scanner/storage, monitoring, backup drills and engineering/security release approval |

## Ordered implementation plan

### 0. Stabilize runtime and data contracts

- CI, packaging and Docker now target Python 3.12. Complete PostgreSQL migration verification and production runtime checks.
- Make Alembic the production schema path; keep create_all for disposable local/test databases only.
- Version engineering schemas, calculations, scenarios, source records, energy/lifecycle studies and artifacts.
- Standardize evidence fields: value, unit, source type/reference, source date, entered/extracted/verified state, reviewer and uncertainty/range.
- Add editable project draft revisions independently of immutable calculation snapshots.

**Gate:** clean PostgreSQL and SQLite databases migrate from 0001 to head; existing audit and calculation history survives; packaging, CI and runtime agree on Python version.

### 1. Finish identity, organization ownership and security

Build on migration 0005:

- Add email verification, password recovery, MFA, token rotation and audited invitations. Signed-in users can change passwords; old sessions are revoked by token version. Database-backed IP/account throttling, token revocation and member deactivation are implemented.
- Browser sessions use HTTP-only same-site cookies with CSRF protection; logout revokes bearer/cookie tokens; password changes invalidate all sessions; admins can deactivate members; sign-in attempts are throttled by account and IP. Email verification, password recovery, MFA, invitations and richer organization settings remain to implement.
- Add organization foreign keys and a deny-by-default authorization service for every project child, document, scenario and export resource.
- An audited legacy-ownership migration command now supports dry run and requires an explicit verified project-to-organization map; never assign shared legacy projects to whichever organization registers first.
- Configure whether organization self-registration is enabled. Define RBAC: admin manages members/settings; engineer edits and calculates; viewer reads/exports.

**Gate:** unauthenticated sensitive routes fail; cross-tenant tests cover projects, calculations, scenarios, documents and exports; account recovery/deactivation invalidates access; actor and organization are recorded in audit events.

### 2. Manufacturer intake, source register and documents

- Add structured intake for promoter/manufacturer, plant/site, products and grades, target/observed output, operating calendar, route, location, constraints, investment range, commissioning target and digitization maturity.
- Add project source register and draft revision editor with provenance and verification state per value.
- Add tenant/project-scoped encrypted document storage, size/type limits, malware scanning, audited deletion and upload. (Signed download URLs and retention policy remain.)
- Extract text/tables from PDF, XLSX, DOCX and CSV. Persist candidates separately and require a reviewer to confirm/reject each candidate with page/sheet/row location before it becomes project evidence; confirmed evidence does not silently change engineering inputs.
- Start with machine quotes/datasheets, electricity bills, fuel invoices, production records and BOMs. Provide asynchronous processing, retry and failure states; OCR is a fallback with confidence reporting. Current extraction is synchronous, supports PDF/XLSX/DOCX/CSV only, and caps files/candidates.

**Gate:** tenant isolation, file validation/scanning, extraction provenance, confirmation, deletion and reprocessing are tested; extraction never silently overwrites confirmed input.

### 3. Equipment catalogue and selection

- Add versioned equipment records: category, route/stage, manufacturer/vendor/model, rated capacity/range/unit, load, fuels/utilities, efficiency conditions, footprint/foundation/installation, maintenance, useful life, automation interfaces, purchase/install price, currency, source/date/region, quote and validation status.
- Separate shared technical catalogue, organization-owned assets and quotations. Do not seed fictional vendors or prices.
- Validate capacity units, operating ranges, dependencies, parallel equipment, redundancy, margins and upstream/downstream fit. Explain unmet requirements.
- Compare fitness before purchase cost, then sourced energy, installation, maintenance, integration/downtime, replacement, useful life, warranty and support.
- Ingest quotes/datasheets through document intake and require user confirmation. Missing prices show quotation required.

**Gate:** organization-scoped CRUD/search; unit and compatibility tests; each recommendation links to a source or is marked unverified. Vendor recommendations stay disabled pending engineering validation.

### 4. Validate and complete steel re-rolling engineering

Keep standalone re-rolling separate from melting/casting steelmaking.

- Provide editable route templates for inspection, storage/handling, reheating, optional descaling, roughing/intermediate/finishing, cutting, cooling, optional straightening, inspection, bundling, storage and dispatch.
- Model optional/bypassed stages, parallel lines, rework loops, scrap/by-products, buffers/inventory points and product/grade/section mix.
- Calculate stage input, accepted output, rework return, recoverable by-product, unrecoverable loss and residual. Reconcile each stream once; never double count scrap.
- Separate rated, practical, observed and accepted capacity. Add changeover, maintenance, availability, utilization, redundancy and capacity margin per stage.
- Version any benchmark coefficient with source and process conditions. Until process engineers validate formulas, retain screening-only status.
- Add product grade and quality constraints before treating outputs as equivalent.

**Gate:** process engineers approve definitions, units and vectors; hand calculations match; mass balance meets stated tolerance; integrated steelmaking cannot use the rolling route.

### 5. Energy and utility architecture

Meter evidence is primary; model estimates are secondary.

- Model multiple electricity connections/meters, monthly kWh/demand, contract and maximum demand, tariff slabs/time bands, fixed/demand charges, taxes, power factor/penalties, captive generation, solar and storage when schedules/tariffs are entered.
- Model fuel type, consumption/purchase unit, delivered price, GCV/NCV/unit, moisture, transport/storage and equipment efficiency.
- Model water, steam, compressed air, cooling/chilled water, gases, wastewater and ETP with quantity/unit/rate/cost/source/period.
- Estimate machine energy from connected load only when operating factor and schedule are provided. Mark it as an estimate and reconcile against meter readings. Never insert generic kWh/t.
- For reheating, calculate heat balance only from entered or reviewed billet properties, temperatures, fuel heat content, efficiency and losses; report uncertainty ranges when needed.
- Reconcile monthly modeled usage and costs against bills and show residuals.

**Gate:** unit conversions, tariff/fuel calculations and meter reconciliation have tests and engineering review. Missing utility inputs keep results visibly incomplete.

### 6. Complete techno-economic and lifecycle engine

- Normalize cost lines with currency/date/source/tax inclusion: materials, energy, labor, maintenance, consumables, waste/by-products, freight, water/effluent, software, land/building, civil, machinery, installation, EPC, commissioning, training, downtime, financing, taxes, working capital, replacements and decommissioning.
- Separate actual, quote, reference, estimate and assumption. Allow ranges and escalation only from user inputs.
- Show completeness rollups; partial totals cannot be called total CAPEX/OPEX.
- Calculate working capital by inventory, receivable and payable balances/days.
- Add annual cash flow with ramp-up, production, user-supplied escalation, replacement, salvage, tax and financing when configured. Report NPV, valid IRR, payback, TCO, unit cost and sensitivities with boundaries and missing categories.
- Do not rank scenarios with mismatched quality, throughput, currency, period or cost scope.

**Gate:** independent financial fixtures reproduce results; unknown cost classes remain visible; savings are withheld when inputs/equivalence are incomplete.

### 7. Factory architecture and scenario generation

- Reconstruct AS-IS from confirmed assets, process, utilities, software and operating evidence.
- Generate TO-BE candidates from explicit constraints and compatible catalogue items. Preserve, retrofit, parallelize or replace only when technical rules permit.
- For greenfield, produce only configurations passing process capacity, materials, utilities, site/product constraints and implementation requirements.
- Compare equal saleable output and quality. Explain every change, source, assumption, bottleneck/capacity and energy effect, cost delta, uncertainty and review requirement.
- Let users lock components and edit assumptions. Include retain-existing alternatives; do not optimize on purchase price alone.
- States include feasible, conditional, infeasible and insufficient data. Flag engineering-review requirements.

**Gate:** existing plant generates a traceable baseline and two feasible alternatives when data permits; greenfield hard constraints never pass invalid designs; retaining existing assets is a valid result.

### 8. Automation, IT/OT, AI workflow and ML

- Model PLC/SCADA/historian, MES/ERP/QMS/LIMS, network/security zones, identity, backup/DR, support and interfaces. Recommend minimum sufficient architecture and allow retaining existing systems.
- Start integrations read-only, isolated by credentials/network boundary and approved scope. Do not add machine-control endpoints.
- Record agent steps and provenance: intake proposals, extracted candidates, deterministic engineering calculations, architecture alternatives, reviewer decision. Require human approval for high-impact changes.
- LLMs explain results and ask for missing facts; deterministic services own calculation outputs. No agent may approve a design or write to plant equipment.
- Introduce ML only when route-specific real data, lawful use, quality checks and an evaluation design exist. Keep status not trained until training and holdout metrics are recorded.

**Gate:** agent actions are auditable/reproducible and approvals explicit; ML status reflects real evaluation; no automated machine control.

### 9. Deliverables and review workflow

- Extend Excel into input/source, process, material, equipment, utility, cost, scenario, cash-flow, sensitivity and review sheets.
- Recalculate using LibreOffice/Excel in CI and compare values with API results. Validate formulas and prohibit unexpected external links/macros.
- PDF report includes revision, route boundary, flow diagram, balances, equipment/utility schedules, estimate class, alternatives, sources, assumptions, exclusions, sensitivity and review status.
- Generate implementation schedule/dependencies/commissioning/risks only from sourced inputs or explicit assumptions.
- Store artifacts against exact input, calculation, scenario and source revisions.

**Gate:** Excel/API parity passes; PDF never implies construction approval; artifacts reproduce or identify generator version.

### 10. Production assurance and controlled release

- CI covers supported Python versions, PostgreSQL/SQLite migrations, invariants/property tests, API, UI/accessibility, spreadsheet parity, PDF, container, security/dependency scans and smoke tests.
- Add backup/restore drills, retention/deletion process, secret rotation, monitoring, job metrics, runbooks and incident handling.
- Review tenant boundaries, sessions, uploads, object storage, PII/logs, CORS, rate limits and backups.
- Deploy to staging first; pilot with consented manufacturers and read-only integrations. Do not release public multi-tenant service before security and engineering gates pass.
- Retire disconnected forecasting assets only after retention/deployment references are resolved; preserve legacy audit history.

**Gate:** rollback and restore work; all acceptance cases pass; security and steel-route process engineers approve the release.

## Acceptance tests from the directive

1. Existing plant produces source-traceable baseline; blanks remain visibly incomplete.
2. Two technically feasible alternatives are generated when supported inputs exist.
3. Alternatives compare equal accepted output and product quality.
4. Greenfield generates a preliminary constrained configuration for supported route.
5. Input changes update dependent results and retain immutable prior revisions.
6. Every important parameter/recommendation has a source or explicit assumption.
7. Workbook recalculates and matches API results within declared precision.
8. No unsupported savings claims are made.
9. ML is never called trained/validated without real data and holdout evaluation.
10. Retaining existing software/equipment remains a viable recommendation.

## Completion definition

Business A is complete when all acceptance journeys pass for the supported steel route, its engineering model has independent validation, tenant/security controls pass review, and reports reconcile to deterministic API results. Other routes stay research-stage until their own evidence and engineering gates pass.

Real machine prices, site tariffs, production records, process limits and approvals must come from customer evidence, source-backed references, quotations or qualified reviewers. Implementation may provide configurable fields and mark missing values; it must not fabricate these facts.

## Completion cycle record — 2026-12-06

### Implemented in this cycle

- `src/tmt_mlops/industrial/identity.py`, `src/tmt_mlops/api/main.py`, migration `0017_account_recovery_mfa_invitations.py`: password-recovery tokens, authenticator MFA with one-time hashed recovery codes, organization invitations with expiry/revoke/accept, member role assignment/removal/ownership transfer, and migration-backed account security fields.
- `src/tmt_mlops/industrial/it_ot.py`, `src/tmt_mlops/api/main.py`: deterministic steel-route IT/OT architecture recommendations with read-only integration boundaries, network/cybersecurity controls, protocol placeholders and explicit external-validation status.
- `src/tmt_mlops/industrial/lifecycle.py`: added customer-supplied tax/financing/replacement fields, break-even output, sensitivity factor storage and more explicit financial limitations. This remains pre-tax/unlevered unless inputs are supplied and independently reviewed.
- `src/tmt_mlops/api/main.py`: document extraction retry endpoint reprocesses clean documents and preserves original/reviewed-document safety.

- `src/tmt_mlops/industrial/scenario_engine.py`: deterministic, bounded combinations of active engineer-reviewed catalogue items for stage capacity shortfalls. Candidates include explicit equipment changes, recalculated capacity, sourced incremental CAPEX, utility/site/evidence gates, an investment ceiling, skipped opportunities and disclosed score methods. Unsupported energy and automation alternatives are explicitly skipped. This is not a full factory optimizer or clean-sheet greenfield designer.
- `src/tmt_mlops/industrial/models.py`, `alembic/versions/0015_scenario_generation.py`, `src/tmt_mlops/api/main.py`: immutable generation snapshots bind the saved calculation, project draft and energy study revisions. A generated candidate can be compared only from its saved snapshot and original baseline revision. Tenant checks and engineer/admin authorization apply.
- `src/tmt_mlops/industrial/economics.py`, `web/index.html`: generated and manual project comparisons withhold savings, payback and NPV until a quality specification, reviewer and date are recorded. The comparison remains an entered-input screening calculation.
- `src/tmt_mlops/industrial/lifecycle.py`: monthly OPEX, 5/10-year TCO outputs, working-capital release, explicit annual cash flows, and IRR withholding when cash flows have multiple sign changes. CAPEX costs are not escalated as OPEX. This remains pre-tax and unlevered.
- `src/tmt_mlops/industrial/models.py`, `alembic/versions/0016_document_deduplication.py`, `src/tmt_mlops/api/main.py`: same-file re-uploads to the same project return the existing document and a uniqueness constraint protects concurrent duplicate uploads.
- `scripts/browser_smoke.py`, optional `browser` dependency in `pyproject.toml`: repeatable Playwright journey covers the fixed synthetic demo and file-privacy boundary, registration, discovery and operating-system package generation, large CSV/XLSX upload and prefill, measured-output evaluation, existing/greenfield calculation, generation, comparison, Excel/PDF downloads, mobile overflow, member creation, viewer restrictions and logout.
- Fixed initial-project selection and first-calculation UI state so the workspace does not try to populate empty input snapshots and reveals scenario/export actions after the first calculation.
- Added a versioned manufacturer discovery record for company/site scope, existing software and records, process owners, inputs/outputs, handoff methods, approvals, update cadence, adequacy, reported pain points and evidence references. A deterministic AS-IS map visualizes only the user-entered systems and workflows, records unknown ownership/source gaps, and emits conservative KEEP/CONFIGURE/INTEGRATE/REVIEW candidates. These are not approved implementation plans, product selections, quotes or investment recommendations; no connection is activated. New or uncalculated projects now start with blank material/equipment names, and selecting a project without saved calculations clears the prior project's case inputs.
- Removed pre-existing Ruff violations blocking the configured CI lint command in legacy pipeline modules and the healthcheck.

### Verification evidence

- Latest backend suite: 30 passed, including persisted end-to-end reviewed-catalogue candidate generation/comparison, tenant/history tests, duplicate uploads and lifecycle calculations; Starlette/httpx compatibility deprecation warnings remain.
- Ruff: `python -m ruff check src tests scripts dags` passed.
- Bandit: `python -m bandit -r src -q` passed after removing two low-severity findings.
- Dependency audit: `python -m pip_audit -r requirements.txt` passed after upgrading FastAPI/Starlette to patched pinned versions.
- Fresh SQLite Alembic upgrade reached `0016_document_deduplication (head)`.
- Playwright Chromium smoke passed against a local Uvicorn/SQLite instance. It created both existing and greenfield projects, calculated, generated and compared the retained candidate, downloaded actual XLSX and PDF files, checked 390px overflow, created/logged in a viewer and confirmed write controls were disabled. The screenshot is stored in the host temp directory, not the repository.
- Compose YAML validation remains dependent on dummy local variables for required secrets. PostgreSQL/Docker runtime and workbook formula recalculation were not verified.

## Operating-system package generation cycle

Implemented a target capability planner based on the saved discovery map, with per-process KEEP/CONFIGURE/INTEGRATE/REVIEW candidates, modules derived from reported functions, record-level integration specifications, explicit software-selection and ML-readiness gates, and costs kept separate when scope or currency is incomplete. It creates a populated non-macro workbook, architecture/software/integration/ML JSON and CSV files, implementation checklist, PDF review report, and—when present—the exact saved engineering and lifecycle outputs.

Generated ZIPs are immutable, encrypted with the document AES-GCM key, scoped through the project tenant, tied to draft/input/energy/lifecycle revisions, checksum-verified on download, and recorded in migration `0018_operating_system_packages`. The public demo now calls the same generator for a fixed synthetic example; its API receives no edited demo values or uploaded CSVs. The browser workspace offers package generation/history to admins and engineers and read/download access to viewers.

Verification so far: the complete test suite passed (**60 tests**), Ruff passed, Python compilation passed, `git diff --check` passed, and a fresh SQLite database migrated to `0018_operating_system_packages (head)`. The updated Playwright journey passed against an isolated Uvicorn/SQLite preview on port 8766; it exercised the synthetic demo and file-privacy boundary, package generation/download, upload/prefill, measured-output evaluation, existing/greenfield calculations, exports, mobile width and viewer restrictions. Excel formula recalculation, PostgreSQL/Docker, asynchronous durable workers, production software selection, custom application generation, authorized live integrations, customer/plant evidence, ML training/holdouts and independent engineering/security/finance approvals remain open.

### Remaining gates and acceptance criteria

| Gate | Current state | Evidence needed to close |
|---|---|---|
| Stage alternative generation | Implemented, tested for the modeled stage capacity case | Existing factory with reviewed records yields at least two technically feasible, source-backed candidates across full process stages; greenfield clean-sheet route, material topology, downstream and physical constraints verified |
| Lifecycle finance | Partially implemented | Tax, financing, replacements, uncertainty/sensitivity and independent financial fixtures approved |
| Documents | Partially implemented | Durable async worker/retry, OCR for images/scanned PDFs, failed-job recovery and candidate provenance tests; current extraction is synchronous |
| Excel parity | Unverified | Recalculate generated formulas with Excel/LibreOffice in CI and compare API values within named tolerances |
| Security/account operations | Partially implemented | Recovery, MFA, invitations and independent tenant/security review |
| IT/OT architecture | Preliminary only | Source-backed site design and security review; live interfaces require authorization and connection testing |
| Operating-system generation | Implemented, preliminary | Encrypted revisioned package, populated workbook, specifications, reports, source binding, tenant access and fixed synthetic demo pass tests; workbook-engine parity and customer rollout remain unverified |
| Software selection and custom applications | Not implemented | Source-backed catalogue, fit comparison, verified pricing and tested deployable custom software |
| ML selection and promotion | Readiness gates only | Authorized measured records, quality checks, independent temporal/site holdouts, model comparison, review and human promotion |
| Production database/container | Unverified here | PostgreSQL migration, transaction/rollback and restore drills; Docker image/container health and browser journey against that stack |
| Engineering route validation | External validation required | Qualified steel re-rolling process engineer approves model boundary, definitions, balances and validated operating fixtures from actual plant evidence |

Launch for local development: install the project (`pip install -e .`), set `AUTH_SECRET`, `DOCUMENT_ENCRYPTION_KEY`, `DATABASE_URL=sqlite:///./data/industrial_os.db`, and `ALLOW_ORGANIZATION_REGISTRATION=true` for an intentionally open local signup; then run `alembic upgrade head` and `uvicorn tmt_mlops.api.main:app --host 127.0.0.1 --port 8000` with `PYTHONPATH=src` (or install the package editable). For browser verification, install `pip install -e '.[browser]'`, install Playwright Chromium with `python -m playwright install chromium`, start the API, then run `python scripts/browser_smoke.py --base-url http://127.0.0.1:8000`.
