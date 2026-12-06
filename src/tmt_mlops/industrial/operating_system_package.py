from __future__ import annotations

import csv
import copy
import io
import json
import math
import re
import zipfile
from datetime import UTC, datetime
from html import escape
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from tmt_mlops.industrial.exports import build_pdf, build_workbook
from tmt_mlops.industrial.operating_system import (
    OperatingSystemDiscoveryRequest,
    build_as_is_architecture,
    build_target_operating_system,
)


GENERATOR_VERSION = "operating-system-package-1.0"
SETUP_COST_KEYS = (
    ("platform_configuration", "Platform setup and configuration"),
    ("data_migration", "Spreadsheet mapping and data migration"),
    ("interface_implementation", "Future connector / interface allowance"),
    ("training_go_live", "Training and workflow setup"),
)
ANNUAL_COST_KEYS = (
    ("software_subscription", "Platform and software subscription"),
    ("hosting_security", "Hosting, backup and security"),
    ("support_maintenance", "Support and maintenance"),
    ("manual_data_stewardship", "Manual data stewardship"),
)
IMPLEMENTATION_STAGES = (
    ("01", "Confirm discovery", "Validate system inventory, process steps, owners, handoffs and source evidence."),
    ("02", "Review capability scope", "Confirm module requirements and existing-system coverage with accountable process owners."),
    ("03", "Source software and cost evidence", "Obtain product-fit evidence, regional support terms, licensing and vendor quotations."),
    ("04", "Approve integration design", "Define field-level mapping, units, authentication, error handling and reconciliation; authorize read-only scope."),
    ("05", "Configure operating records", "Configure approved workbooks or selected software, roles, permissions and import validation."),
    ("06", "Test and reconcile", "Test representative imports, approvals, totals, access controls, backup and recovery with users."),
    ("07", "Review before deployment", "Record engineering, security, finance and business-owner approvals; deployment remains a separate activity."),
)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8")


def _safe_spreadsheet_text(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_spreadsheet_text(value) for value in row])
    return output.getvalue().encode("utf-8-sig")


def _finite_amount(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def build_cost_scope(
    project: dict,
    profile: dict,
    calculation: dict | None,
    lifecycle: dict | None,
) -> dict:
    architecture_profile = profile.get("industrial_os_architecture", {})
    architecture_profile = architecture_profile if isinstance(architecture_profile, dict) else {}
    register = architecture_profile.get("cost_register", {})
    register = register if isinstance(register, dict) else {}
    it_ot = architecture_profile.get("it_ot", {})
    it_ot = it_ot if isinstance(it_ot, dict) else {}
    it_ot_result = it_ot.get("result", {})
    components = it_ot_result.get("components", []) if isinstance(it_ot_result, dict) else []
    currency = register.get("currency_code")
    reported_system_costs = [
        {
            "system": item.get("name"),
            "amount": item.get("annual_cost"),
            "currency": item.get("cost_currency"),
            "source_reference": item.get("cost_source"),
            "included_in_combined_total": False,
            "reason_excluded": "Review for overlap with OS subscription/support cost lines before aggregation.",
        }
        for item in profile.get("operating_system_discovery", {}).get("systems", [])
        if item.get("annual_cost") is not None
    ]

    def lines_for(timing: str, definitions: tuple[tuple[str, str], ...]) -> list[dict]:
        configured = register.get(timing, {})
        configured = configured if isinstance(configured, dict) else {}
        return [
            {
                "key": key,
                "name": label,
                "amount": configured.get(key, {}).get("amount")
                if isinstance(configured.get(key, {}), dict)
                else None,
                "currency": currency,
                "source_reference": configured.get(key, {}).get("source_reference")
                if isinstance(configured.get(key, {}), dict)
                else None,
            }
            for key, label in definitions
        ]

    setup_lines = lines_for("setup", SETUP_COST_KEYS)
    annual_lines = lines_for("annual", ANNUAL_COST_KEYS)
    component_setup = [item.get("initial_cost") for item in components]
    component_annual = [item.get("recurring_cost") for item in components]
    known_setup = sum(line["amount"] for line in setup_lines if _finite_amount(line["amount"]))
    known_setup += sum(value for value in component_setup if _finite_amount(value))
    known_annual = sum(line["amount"] for line in annual_lines if _finite_amount(line["amount"]))
    known_annual += sum(value for value in component_annual if _finite_amount(value))

    result = calculation.get("result", {}) if calculation else {}
    plant_capex = result.get("capex") if isinstance(result, dict) else None
    plant_opex = result.get("annual_opex") if isinstance(result, dict) else None
    plant_currency = result.get("currency_code") if isinstance(result, dict) else None
    os_lines_complete = all(
        _finite_amount(line["amount"]) and bool(line["source_reference"])
        for line in setup_lines + annual_lines
    )
    component_costs_complete = all(
        _finite_amount(item.get("initial_cost"))
        and _finite_amount(item.get("recurring_cost"))
        and bool(item.get("source_reference"))
        for item in components
    )
    currency_matches = bool(currency and plant_currency and currency == plant_currency)
    combined_total = None
    if (
        calculation
        and os_lines_complete
        and component_costs_complete
        and currency_matches
        and _finite_amount(plant_capex)
        and _finite_amount(plant_opex)
    ):
        combined_total = plant_capex + plant_opex + known_setup + known_annual

    return {
        "schema_version": "operating-system-cost-scope-1.0",
        "currency": currency,
        "industrial_os_setup_lines": setup_lines,
        "industrial_os_annual_lines": annual_lines,
        "it_ot_components": components,
        "reported_existing_system_costs": reported_system_costs,
        "known_setup_subtotal": known_setup,
        "known_annual_subtotal": known_annual,
        "entered_amounts_are": "customer-entered or preliminary assumptions; not independently verified",
        "vendor_price_selection": "quotation_required",
        "factory_screening": {
            "input_revision": calculation.get("input_revision") if calculation else None,
            "currency": plant_currency,
            "screened_capex": plant_capex,
            "screened_annual_opex": plant_opex,
            "calculation_status": "available" if calculation else "not_calculated",
        },
        "combined_first_year_screening_total": combined_total,
        "combined_total_status": (
            "complete_for_entered_screening_scope"
            if combined_total is not None
            else "incomplete_or_currency_mismatch"
        ),
        "combined_total_scope": (
            "Screened factory CAPEX + screened annual plant OPEX + entered OS setup + entered first-year OS operation. "
            "This is not a complete project investment total and excludes any unentered lifecycle categories."
        ),
        "lifecycle_study_revision": lifecycle.get("study_revision") if lifecycle else None,
        "lifecycle_result": lifecycle.get("result") if lifecycle else None,
        "missing_or_unverified_scope": [
            "Vendor quotations and licensing terms are not sourced by this package.",
            "Site, building, installation, taxes, financing and deployment costs are not included unless separately captured in the saved lifecycle study.",
            "A known subtotal is not a complete cost total.",
        ],
    }


def _build_operating_workbook(
    project: dict,
    discovery: dict,
    target: dict,
    cost_scope: dict,
    generation_revision: int,
) -> bytes:
    workbook = Workbook()
    start = workbook.active
    start.title = "Start Here"
    start.append(["Industrial OS operating workbook", "Project-specific planning package"])
    start_rows = [
        ["Project", project.get("name")],
        ["Site", discovery.get("site_name") or project.get("location") or "Not stated"],
        ["Evidence mode", discovery.get("data_mode", "preliminary_planning")],
        ["Provenance", target.get("provenance_label") or "Project-entered; not independently verified."],
        ["Generation revision", generation_revision],
        ["Reported systems", "=COUNTA('System Register'!A2:A101)"],
        ["Reported processes", "=COUNTA('Process Register'!A2:A51)"],
        ["Documented handoffs", "=COUNTA('Integration Specs'!A2:A101)"],
        ["Capability modules", "=COUNTA('Module Requirements'!A2:A101)"],
        ["Software selection", "Not performed; no sourced product catalogue configured"],
        ["ML status", "Not trained or validated"],
        ["Known OS setup subtotal", cost_scope["known_setup_subtotal"]],
        ["Known OS annual subtotal", cost_scope["known_annual_subtotal"]],
        [
            "Combined first-year screening total",
            cost_scope["combined_first_year_screening_total"]
            if cost_scope["combined_first_year_screening_total"] is not None
            else "Unavailable: cost scope is incomplete or currencies do not match",
        ],
        ["Workbook compatibility", "Excel 2016+ and LibreOffice; standard formulas; no macros or external links."],
        ["Use boundary", "Planning and review aid only; no system is configured or connected by this workbook."],
    ]
    for row in start_rows:
        is_formula = row[0] in {
            "Reported systems", "Reported processes", "Documented handoffs", "Capability modules",
        }
        start.append([row[0], row[1] if is_formula else _safe_spreadsheet_text(row[1])])

    systems = workbook.create_sheet("System Register")
    systems.append(["System or record", "Category", "Owner", "Data transfer", "Annual cost", "Currency", "Cost source", "Evidence status"])
    for item in discovery.get("systems", []):
        systems.append([
            _safe_spreadsheet_text(item.get("name")),
            item.get("category"),
            _safe_spreadsheet_text(item.get("owner")),
            item.get("data_transfer"),
            item.get("annual_cost"),
            item.get("cost_currency"),
            _safe_spreadsheet_text(item.get("cost_source")),
            "Reported; not independently verified",
        ])

    processes = workbook.create_sheet("Process Register")
    processes.append([
        "Department", "Activity", "Current method", "Systems", "Owner", "Inputs", "Outputs",
        "Handoff", "Approvals", "Update frequency", "Adequacy", "Pain points",
        "Evidence reference", "Target action", "Action rationale", "Review status",
    ])
    decisions = target.get("process_decisions", [])
    for index, item in enumerate(discovery.get("processes", [])):
        decision = decisions[index] if index < len(decisions) else {}
        processes.append([
            _safe_spreadsheet_text(item.get("department")),
            _safe_spreadsheet_text(item.get("activity")),
            item.get("current_method"),
            _safe_spreadsheet_text(", ".join(item.get("system_names", []))),
            _safe_spreadsheet_text(item.get("owner")),
            _safe_spreadsheet_text(", ".join(item.get("inputs", []))),
            _safe_spreadsheet_text(", ".join(item.get("outputs", []))),
            item.get("handoff_method"),
            _safe_spreadsheet_text(item.get("approvals")),
            _safe_spreadsheet_text(item.get("update_frequency")),
            item.get("adequacy"),
            _safe_spreadsheet_text(", ".join(item.get("pain_points", []))),
            _safe_spreadsheet_text(item.get("evidence_reference")),
            decision.get("action", "REVIEW"),
            _safe_spreadsheet_text(decision.get("rationale")),
            "Preliminary candidate; human review required",
        ])

    modules = workbook.create_sheet("Module Requirements")
    modules.append([
        "Module", "Business domain", "Required for reported processes", "Preliminary action",
        "Requirement basis", "Vendor selected", "Pricing", "Deployment",
    ])
    for item in target.get("business_modules", []):
        modules.append([
            item.get("module_id"),
            item.get("domain"),
            _safe_spreadsheet_text(", ".join(item.get("required_for", []))),
            item.get("action"),
            _safe_spreadsheet_text(item.get("rationale")),
            "No",
            "Quotation required",
            "Not implemented",
        ])

    integrations = workbook.create_sheet("Integration Specs")
    integrations.append([
        "Data record", "Source process", "Destination process", "Source systems",
        "Destination systems", "Reported handoff", "Field mapping", "Update frequency",
        "Authentication", "Error handling", "Reconciliation", "Security", "Cost", "Status",
    ])
    for item in target.get("integration_specifications", []):
        integrations.append([
            _safe_spreadsheet_text(item.get("data")),
            _safe_spreadsheet_text(", ".join(item.get("source_processes", []))),
            _safe_spreadsheet_text(", ".join(item.get("target_processes", []))),
            _safe_spreadsheet_text(", ".join(item.get("source_systems", []))),
            _safe_spreadsheet_text(", ".join(item.get("destination_systems", []))),
            item.get("type"),
            item.get("field_mapping"),
            "Not provided",
            item.get("authentication"),
            item.get("error_handling"),
            item.get("reconciliation"),
            _safe_spreadsheet_text(" ".join(item.get("security_requirements", []))),
            "Quotation required",
            "Specification only; not connected",
        ])

    software = workbook.create_sheet("Software Review")
    software.append([
        "Product", "Functions covered", "Uncovered functions", "Configuration",
        "Customization", "Integrations", "Initial cost", "Recurring cost",
        "Source", "Selection status",
    ])
    for item in discovery.get("systems", []):
        software.append([
            _safe_spreadsheet_text(item.get("name")),
            "Not assessed",
            "Not assessed",
            "Not assessed",
            "Not assessed",
            "Not assessed",
            None,
            item.get("annual_cost"),
            _safe_spreadsheet_text(item.get("cost_source")),
            "Existing reported system; fit not verified",
        ])
    if not discovery.get("systems"):
        software.append(["No existing product entered", "Unknown", "Unknown", "Unknown", "Unknown", "Unknown", None, None, None, "No vendor selected"])

    plan = workbook.create_sheet("Implementation Plan")
    plan.append(["Stage", "Work item", "Acceptance evidence", "Owner", "Schedule", "Status", "Dependency / gate"])
    for number, name, description in IMPLEMENTATION_STAGES:
        plan.append([
            number, name, _safe_spreadsheet_text(description), "Not assigned", "Not scheduled",
            "Not started", "Customer owner and qualified review required",
        ])

    ml = workbook.create_sheet("ML Readiness")
    ml.append(["Prediction task", "Status", "Required measured data", "Training", "Validation", "Metrics", "Promotion"])
    tasks = target.get("machine_learning", {}).get("tasks", [])
    for item in tasks:
        ml.append([
            item.get("task"), item.get("status"), _safe_spreadsheet_text(item.get("candidate_data_requirements")),
            item.get("training"), item.get("validation"), "Not available", item.get("promotion"),
        ])
    if not tasks:
        ml.append(["No task justified by the entered processes", "Not assessed", "Real authorized records required", "Not performed", "Not performed", None, "Not eligible"])

    action_validation = DataValidation(
        type="list",
        formula1='"KEEP,INTEGRATE,CONFIGURE,BUY,BUILD,AUTOMATE,REPLACE,RETIRE,REVIEW"',
        allow_blank=False,
    )
    processes.add_data_validation(action_validation)
    if processes.max_row > 1:
        action_validation.add(f"N2:N{processes.max_row}")
    adequacy_validation = DataValidation(type="list", formula1='"adequate,needs_improvement,unknown"', allow_blank=True)
    processes.add_data_validation(adequacy_validation)
    if processes.max_row > 1:
        adequacy_validation.add(f"K2:K{processes.max_row}")

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        if sheet.max_row > 1:
            sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24353D")
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        for column in sheet.columns:
            values = [len(str(cell.value or "")) for cell in list(column)[:100]]
            width = min(54, max(14, (max(values) if values else 14) + 2))
            sheet.column_dimensions[get_column_letter(column[0].column)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def _report_pdf(
    project: dict,
    discovery: dict,
    target: dict,
    cost_scope: dict,
    generation_revision: int,
    manifest: dict,
) -> bytes:
    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output, pagesize=landscape(A4), rightMargin=14 * mm, leftMargin=14 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Industrial OS · Operating-system planning package", styles["Title"]),
        Paragraph(
            f"Project: {escape(str(project.get('name') or 'Unnamed project'))} · "
            f"Mode: {escape(str(project.get('mode') or 'Not stated'))} · "
            f"Generation: {generation_revision} · "
            f"Draft revision: {manifest.get('source_revisions', {}).get('draft')}",
            styles["Normal"],
        ),
        Paragraph(escape(str(target.get("provenance_label") or "Project-entered data; not independently verified.")), styles["Normal"]),
        Spacer(1, 5 * mm),
        Paragraph("Target operating-system scope", styles["Heading2"]),
    ]
    module_rows = [["Capability module", "Domain", "Reported processes", "Action", "Selection status"]]
    module_rows.extend([
        [
            Paragraph(escape(str(item.get("module_id"))), styles["BodyText"]),
            Paragraph(escape(str(item.get("domain"))), styles["BodyText"]),
            Paragraph(escape(", ".join(item.get("required_for", [])),), styles["BodyText"]),
            escape(str(item.get("action"))),
            "Preliminary · review required",
        ]
        for item in target.get("business_modules", [])
    ])
    if len(module_rows) == 1:
        module_rows.append(["No module identified", "No process rows entered", "—", "REVIEW", "Add discovery data"])
    story.append(Table(module_rows, repeatRows=1, colWidths=[43 * mm, 43 * mm, 75 * mm, 25 * mm, 42 * mm], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24353D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CAD3D7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ])))
    story += [Spacer(1, 4 * mm), Paragraph("Process decisions", styles["Heading2"])]
    action_rows = [["Department / process", "Action", "Rationale", "Owner", "Status"]]
    action_rows.extend([
        [
            Paragraph(escape(f"{item.get('department')}: {item.get('process')}"), styles["BodyText"]),
            escape(str(item.get("action"))),
            Paragraph(escape(str(item.get("rationale"))), styles["BodyText"]),
            Paragraph(escape(str(item.get("owner") or "Not assigned")), styles["BodyText"]),
            "Preliminary candidate",
        ]
        for item in target.get("process_decisions", [])
    ])
    if len(action_rows) == 1:
        action_rows.append(["No process decisions", "REVIEW", "Insufficient discovery", "Not assigned", "Add discovery data"])
    story.append(Table(action_rows, repeatRows=1, colWidths=[50 * mm, 22 * mm, 105 * mm, 45 * mm, 40 * mm], style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7ECEE")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CAD3D7")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ])))
    story += [
        Spacer(1, 4 * mm),
        Paragraph("Economics and evidence gates", styles["Heading2"]),
        Paragraph(
            f"Currency: {escape(str(cost_scope.get('currency') or 'not stated'))} · "
            f"Known OS setup subtotal: {cost_scope.get('known_setup_subtotal')} · "
            f"Known annual OS subtotal: {cost_scope.get('known_annual_subtotal')} · "
            f"Combined first-year screening total: "
            f"{cost_scope.get('combined_first_year_screening_total') if cost_scope.get('combined_first_year_screening_total') is not None else 'unavailable; incomplete scope or currency mismatch'}",
            styles["BodyText"],
        ),
        Paragraph(
            "No vendor selection or quote is included. Integration details are specifications only, not active connectors. "
            "ML is not trained or validated unless separately evaluated with authorized measured data. "
            "This package is not an engineering approval or deployment instruction.",
            styles["BodyText"],
        ),
        Spacer(1, 4 * mm),
        Paragraph("Required next steps", styles["Heading2"]),
    ]
    for number, name, description in IMPLEMENTATION_STAGES:
        story.append(Paragraph(f"{number}. {escape(name)} — {escape(description)}", styles["BodyText"]))
    doc.build(story)
    return output.getvalue()


def _safe_slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-._")[:64] or "project"


def build_operating_system_bundle(
    *,
    project: dict,
    discovery: dict,
    as_is_architecture: dict,
    target_architecture: dict,
    profile: dict,
    draft_revision: int,
    input_revision: int,
    generation_id: str,
    generation_revision: int,
    calculation: dict | None = None,
    lifecycle: dict | None = None,
    energy_revision: int | None = None,
    demo: bool = False,
) -> tuple[bytes, dict]:
    cost_scope = build_cost_scope(project, profile, calculation, lifecycle)
    generated_at = datetime.now(UTC).isoformat()
    manifest = {
        "schema_version": GENERATOR_VERSION,
        "generation_id": generation_id,
        "generation_revision": generation_revision,
        "generated_at": generated_at,
        "project": {
            "id": project.get("id"),
            "name": project.get("name"),
            "mode": project.get("mode"),
            "route": project.get("route"),
            "location": project.get("location"),
        },
        "source_revisions": {
            "draft": draft_revision,
            "input": input_revision,
            "energy_study": energy_revision,
            "lifecycle_study": lifecycle.get("study_revision") if lifecycle else None,
        },
        "data_mode": discovery.get("data_mode", "preliminary_planning"),
        "package_status": "preliminary_review_package",
        "synthetic_demo": demo,
        "security_boundary": "No credentials or raw uploaded source documents are included.",
    }
    target_snapshot = copy.deepcopy(target_architecture)
    architecture_profile = profile.get("industrial_os_architecture", {})
    architecture_profile = architecture_profile if isinstance(architecture_profile, dict) else {}
    saved_it_ot = architecture_profile.get("it_ot", {})
    saved_it_ot = saved_it_ot if isinstance(saved_it_ot, dict) else {}
    if isinstance(saved_it_ot.get("result"), dict):
        target_snapshot["industrial_technology"] = {
            "status": "saved_preliminary_it_ot_screening",
            "source_draft_revision": draft_revision,
            "architecture": saved_it_ot["result"],
            "deployment_status": "not_connected",
        }
    workbook = _build_operating_workbook(project, discovery, target_snapshot, cost_scope, generation_revision)
    report = _report_pdf(project, discovery, target_snapshot, cost_scope, generation_revision, manifest)
    process_csv = _csv_bytes(
        ["department", "activity", "current_method", "system_names", "owner", "inputs", "outputs", "handoff_method", "adequacy", "evidence_reference"],
        [
            [
                item.get("department"), item.get("activity"), item.get("current_method"),
                ", ".join(item.get("system_names", [])), item.get("owner"),
                ", ".join(item.get("inputs", [])), ", ".join(item.get("outputs", [])),
                item.get("handoff_method"), item.get("adequacy"), item.get("evidence_reference"),
            ]
            for item in discovery.get("processes", [])
        ],
    )
    system_csv = _csv_bytes(
        ["name", "category", "owner", "data_transfer", "annual_cost", "cost_currency", "cost_source"],
        [
            [
                item.get("name"), item.get("category"), item.get("owner"), item.get("data_transfer"),
                item.get("annual_cost"), item.get("cost_currency"), item.get("cost_source"),
            ]
            for item in discovery.get("systems", [])
        ],
    )
    module_csv = _csv_bytes(
        ["module_id", "domain", "required_for", "action", "vendor_selection", "pricing_status", "deployment_status"],
        [
            [
                item.get("module_id"), item.get("domain"), ", ".join(item.get("required_for", [])),
                item.get("action"), item.get("vendor_selection"), item.get("pricing_status"),
                item.get("deployment_status"),
            ]
            for item in target_snapshot.get("business_modules", [])
        ],
    )
    readme = (
        f"Industrial OS operating-system planning package\n"
        f"Project: {project.get('name') or 'Unnamed project'}\n"
        f"Generation revision: {generation_revision}\n"
        f"Evidence mode: {discovery.get('data_mode', 'preliminary_planning')}\n\n"
        "This is a preliminary review/configuration package generated from saved project discovery. "
        "Customer-entered values have not been independently verified. The workbook is non-macro and "
        "contains no external links. Existing records are preserved as reported; no software product "
        "has been selected, installed, or connected.\n\n"
        "Integration files specify record-level handoffs only. Field mappings, units, credentials, "
        "connection tests, synchronization and deployment are not configured. Never put credentials "
        "in this package. No PLC-control path is provided.\n\n"
        "No ML model is trained or validated by this package. Real authorized data, quality checks, "
        "independent time/site holdouts and human promotion review are required. Synthetic demo data "
        "does not establish customer accuracy.\n\n"
        "The cost register distinguishes known entered subtotals from incomplete totals. Vendor and "
        "implementation prices require sourced quotations. Qualified engineering, security, finance "
        "and business-owner reviews are required before purchase or deployment.\n\n"
        "Contents:\n"
        "- workbooks/master_operating_system.xlsx: shared system, process, module, integration, ML and action registers\n"
        "- reports/operating_system_review.pdf: preliminary review summary\n"
        "- architecture/: reported AS-IS and preliminary target architecture JSON\n"
        "- integrations/: record-level handoff specifications\n"
        "- economics/cost_scope.json: entered costs and completeness status\n"
        "- implementation/: review-gated implementation checklist\n"
    )
    implementation_rows = [
        [number, name, description, "Not assigned", "Not scheduled", "Not started"]
        for number, name, description in IMPLEMENTATION_STAGES
    ]
    implementation_csv = _csv_bytes(
        ["stage", "work_item", "acceptance_evidence", "owner", "schedule", "status"],
        implementation_rows,
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", readme)
        archive.writestr("manifest.json", _json_bytes(manifest))
        archive.writestr("architecture/as_is.json", _json_bytes(as_is_architecture))
        archive.writestr("architecture/target.json", _json_bytes(target_snapshot))
        if isinstance(saved_it_ot.get("result"), dict):
            archive.writestr("architecture/it_ot.json", _json_bytes(saved_it_ot["result"]))
        archive.writestr("source/operating_system_discovery.json", _json_bytes(discovery))
        archive.writestr("source/project_profile.json", _json_bytes(profile))
        archive.writestr("economics/cost_scope.json", _json_bytes(cost_scope))
        archive.writestr("integrations/specifications.json", _json_bytes(target_snapshot.get("integration_specifications", [])))
        archive.writestr("software/selection_report.json", _json_bytes(target_snapshot.get("software_selection", {})))
        archive.writestr("ml/readiness.json", _json_bytes(target_snapshot.get("machine_learning", {})))
        archive.writestr("implementation/plan.csv", implementation_csv)
        archive.writestr("registers/business_processes.csv", process_csv)
        archive.writestr("registers/existing_systems.csv", system_csv)
        archive.writestr("requirements/module_catalog.csv", module_csv)
        archive.writestr("workbooks/master_operating_system.xlsx", workbook)
        archive.writestr("reports/operating_system_review.pdf", report)
        if calculation:
            engineering_input = calculation.get("input", {})
            engineering_result = calculation.get("result", {})
            archive.writestr(
                "source/engineering_calculation.json",
                _json_bytes({
                    "input_revision": calculation.get("input_revision"),
                    "input": engineering_input,
                    "result": engineering_result,
                }),
            )
            archive.writestr(
                "engineering/factory_screening.xlsx",
                build_workbook(project, engineering_input, engineering_result, lifecycle=lifecycle),
            )
            archive.writestr(
                "engineering/factory_screening.pdf",
                build_pdf(project, engineering_input, engineering_result, lifecycle=lifecycle),
            )
        if lifecycle:
            archive.writestr("source/lifecycle_study.json", _json_bytes(lifecycle))
        archive.comment = f"{_safe_slug(str(project.get('name') or 'project'))} · {generation_revision}".encode("utf-8")[:65535]
    return buffer.getvalue(), manifest


def package_filename(project_name: str, generation_revision: int) -> str:
    return f"industrial-os-{_safe_slug(project_name)}-r{generation_revision}.zip"


def build_synthetic_demo_operating_system_preview() -> dict:
    discovery = OperatingSystemDiscoveryRequest.model_validate({
        "data_mode": "preliminary_planning",
        "company_name": "Synthetic sample manufacturer",
        "site_name": "Synthetic sample plant",
        "business_model": "Illustrative steel re-rolling operation; not a customer record.",
        "facility_count": 1,
        "product_lines": ["Synthetic TMT product line"],
        "systems": [
            {
                "name": "Demo production workbook",
                "category": "spreadsheet",
                "owner": "Synthetic demo owner",
                "data_transfer": "file_transfer",
            },
            {
                "name": "Demo accounting system",
                "category": "accounting",
                "owner": "Synthetic demo owner",
                "data_transfer": "manual_reentry",
            },
            {
                "name": "Demo maintenance log",
                "category": "paper",
                "owner": "Synthetic demo owner",
                "data_transfer": "not_connected",
            },
        ],
        "processes": [
            {
                "department": "Stores",
                "activity": "Receive materials and update inventory",
                "current_method": "mixed",
                "system_names": ["Demo production workbook", "Demo accounting system"],
                "owner": "Synthetic demo owner",
                "inputs": ["Purchase order"],
                "outputs": ["Goods receipt", "Inventory balance"],
                "handoff_method": "manual_reentry",
                "update_frequency": "Per receipt (synthetic example)",
                "adequacy": "needs_improvement",
                "pain_points": ["Illustrative re-entry between sample records"],
                "evidence_reference": "Synthetic demonstration assumption only",
            },
            {
                "department": "Production",
                "activity": "Record shift production",
                "current_method": "spreadsheet",
                "system_names": ["Demo production workbook"],
                "owner": "Synthetic demo owner",
                "inputs": ["Inventory balance"],
                "outputs": ["Shift production report"],
                "handoff_method": "file_transfer",
                "update_frequency": "Per shift (synthetic example)",
                "adequacy": "adequate",
                "evidence_reference": "Synthetic demonstration assumption only",
            },
            {
                "department": "Quality",
                "activity": "Record inspection results",
                "current_method": "spreadsheet",
                "system_names": ["Demo production workbook"],
                "owner": "Synthetic demo owner",
                "inputs": ["Shift production report"],
                "outputs": ["Inspection record"],
                "handoff_method": "file_transfer",
                "update_frequency": "Per inspection (synthetic example)",
                "adequacy": "unknown",
                "evidence_reference": "Synthetic demonstration assumption only",
            },
            {
                "department": "Energy",
                "activity": "Review energy use",
                "current_method": "spreadsheet",
                "system_names": ["Demo production workbook"],
                "owner": "Synthetic demo owner",
                "inputs": ["Shift production report"],
                "outputs": ["Energy use report"],
                "handoff_method": "file_transfer",
                "update_frequency": "Monthly (synthetic example)",
                "adequacy": "unknown",
                "evidence_reference": "Synthetic demonstration assumption only",
            },
        ],
    })
    as_is = build_as_is_architecture(discovery)
    target = build_target_operating_system(discovery, as_is)
    project = {
        "id": "synthetic-demo",
        "name": "Synthetic manufacturing demo",
        "mode": "synthetic_demo",
        "route": "steel_re_rolling",
        "location": "Synthetic site",
        "input_revision": 0,
    }
    return {
        "project": project,
        "discovery": discovery.model_dump(mode="json"),
        "as_is_architecture": as_is,
        "target_architecture": target,
        "package_contents": [
            "Shared operating workbook with process, system, module and integration registers",
            "AS-IS and preliminary target architecture JSON",
            "Record-level integration specifications and review-gated implementation checklist",
            "Software selection and ML readiness reports",
            "PDF operating-system review report",
        ],
        "privacy_boundary": (
            "This is a fixed synthetic example. The landing-page form fields and selected CSV files "
            "are not sent to this preview or included in its package."
        ),
    }


def build_synthetic_demo_bundle() -> bytes:
    preview = build_synthetic_demo_operating_system_preview()
    package, _ = build_operating_system_bundle(
        project=preview["project"],
        discovery=preview["discovery"],
        as_is_architecture=preview["as_is_architecture"],
        target_architecture=preview["target_architecture"],
        profile={
            "operating_system_discovery": preview["discovery"],
            "data_mode": "preliminary_planning",
        },
        draft_revision=0,
        input_revision=0,
        generation_id="synthetic-demo",
        generation_revision=1,
        demo=True,
    )
    return package
