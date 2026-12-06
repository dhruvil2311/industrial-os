from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


DataMode = Literal["actual_customer", "preliminary_planning"]


class BusinessSystem(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    category: Literal[
        "erp", "mes", "quality", "maintenance", "accounting", "spreadsheet",
        "paper", "custom_software", "other",
    ] = "other"
    owner: str | None = Field(default=None, max_length=160)
    data_transfer: Literal[
        "integrated", "file_transfer", "manual_reentry", "not_connected", "unknown",
    ] = "unknown"
    annual_cost: float | None = Field(default=None, ge=0)
    cost_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    cost_source: str | None = Field(default=None, max_length=500)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("System name cannot be blank")
        return value.strip()


class BusinessProcess(BaseModel):
    department: str = Field(min_length=1, max_length=100)
    activity: str = Field(min_length=1, max_length=160)
    current_method: Literal[
        "software", "spreadsheet", "paper", "manual", "mixed", "unknown",
    ] = "unknown"
    system_names: list[str] = Field(default_factory=list, max_length=10)
    owner: str | None = Field(default=None, max_length=160)
    inputs: list[str] = Field(default_factory=list, max_length=20)
    outputs: list[str] = Field(default_factory=list, max_length=20)
    handoff_method: Literal[
        "integrated", "file_transfer", "manual_reentry", "not_applicable", "unknown",
    ] = "unknown"
    approvals: str | None = Field(default=None, max_length=500)
    update_frequency: str | None = Field(default=None, max_length=100)
    adequacy: Literal["adequate", "needs_improvement", "unknown"] = "unknown"
    pain_points: list[str] = Field(default_factory=list, max_length=20)
    evidence_reference: str | None = Field(default=None, max_length=500)

    @field_validator("department", "activity", mode="before")
    @classmethod
    def trim_required_names(cls, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Department and activity names cannot be blank")
        return value.strip()

    @field_validator("system_names", "inputs", "outputs", "pain_points")
    @classmethod
    def clean_lists(cls, values):
        cleaned: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str):
                raise ValueError("List entries must be text")
            value = value.strip()
            normalized = _normalize(value)
            if not value:
                continue
            if len(value) > 160:
                raise ValueError("List entries cannot exceed 160 characters")
            if normalized not in seen:
                cleaned.append(value)
                seen.add(normalized)
        return cleaned


class OperatingSystemDiscoveryRequest(BaseModel):
    schema_version: Literal["operating-system-discovery-1.0"] = "operating-system-discovery-1.0"
    data_mode: DataMode = "preliminary_planning"
    company_name: str | None = Field(default=None, max_length=160)
    site_name: str | None = Field(default=None, max_length=160)
    business_model: str | None = Field(default=None, max_length=300)
    facility_count: int | None = Field(default=None, ge=1, le=10000)
    product_lines: list[str] = Field(default_factory=list, max_length=100)
    systems: list[BusinessSystem] = Field(default_factory=list, max_length=100)
    processes: list[BusinessProcess] = Field(default_factory=list, max_length=50)

    @field_validator("product_lines")
    @classmethod
    def clean_product_lines(cls, values):
        cleaned: list[str] = []
        for value in values:
            value = value.strip()
            if value and len(value) > 160:
                raise ValueError("Product lines cannot exceed 160 characters")
            if value:
                cleaned.append(value)
        return cleaned

    @model_validator(mode="after")
    def require_discovery_content(self):
        if not self.systems and not self.processes:
            raise ValueError("Add at least one existing system or business process before generating the map")
        return self


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _node_id(kind: str, label: str, index: int = 0) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", label.casefold()).strip("-")[:36] or "item"
    digest = hashlib.sha256(f"{kind}:{_normalize(label)}:{index}".encode()).hexdigest()[:8]
    return f"{kind}-{slug}-{digest}"


def build_as_is_architecture(discovery: OperatingSystemDiscoveryRequest) -> dict:
    """Map only user-reported systems, workflows, and data handoffs."""
    nodes: list[dict] = []
    edges: list[dict] = []
    observations: list[dict] = []
    system_ids: dict[str, str] = {}
    artifact_ids: dict[str, str] = {}
    output_processes: dict[str, list[int]] = {}
    input_processes: dict[str, list[int]] = {}
    evidence_gaps = 0
    handoffs: list[dict] = []

    def add_system(system: BusinessSystem, index: int) -> str:
        normalized = _normalize(system.name)
        if normalized in system_ids:
            return system_ids[normalized]
        node_id = _node_id("system", system.name, index)
        system_ids[normalized] = node_id
        nodes.append({
            "id": node_id,
            "type": "system",
            "label": system.name,
            "category": system.category,
            "owner": system.owner,
            "data_transfer": system.data_transfer,
            "annual_cost": system.annual_cost,
            "cost_currency": system.cost_currency,
            "cost_source": system.cost_source,
            "evidence_status": "reported_not_independently_verified",
        })
        if not system.owner:
            observations.append({
                "kind": "ownership_gap",
                "message": f"No accountable owner was entered for {system.name}.",
                "source": "user_entry",
            })
        if system.annual_cost is not None and not system.cost_source:
            observations.append({
                "kind": "cost_source_gap",
                "message": f"An annual cost was entered for {system.name} without a source reference.",
                "source": "user_entry",
            })
        return node_id

    for index, system in enumerate(discovery.systems):
        add_system(system, index)

    for process_index, process in enumerate(discovery.processes):
        process_id = _node_id("process", process.activity, process_index)
        nodes.append({
            "id": process_id,
            "type": "business_process",
            "label": process.activity,
            "department": process.department,
            "current_method": process.current_method,
            "owner": process.owner,
            "approvals": process.approvals,
            "update_frequency": process.update_frequency,
            "adequacy": process.adequacy,
            "pain_points": process.pain_points,
            "evidence_reference": process.evidence_reference,
            "evidence_status": "reported_not_independently_verified",
        })
        if not process.owner:
            observations.append({
                "kind": "ownership_gap",
                "message": f"No accountable owner was entered for {process.activity}.",
                "source": "user_entry",
            })
        if not process.evidence_reference:
            evidence_gaps += 1

        reported_systems = process.system_names or []
        for system_index, name in enumerate(reported_systems):
            normalized = _normalize(name)
            system_id = system_ids.get(normalized)
            if system_id is None:
                system_id = add_system(BusinessSystem(name=name), len(discovery.systems) + process_index + system_index)
            edges.append({
                "source": process_id,
                "target": system_id,
                "type": "uses_reported_system",
                "status": "reported_not_independently_verified",
            })

        for direction, artifacts in (("input", process.inputs), ("output", process.outputs)):
            for artifact_index, artifact in enumerate(artifacts):
                normalized = _normalize(artifact)
                artifact_id = artifact_ids.get(normalized)
                if artifact_id is None:
                    artifact_id = _node_id("data", artifact, artifact_index)
                    artifact_ids[normalized] = artifact_id
                    nodes.append({
                        "id": artifact_id,
                        "type": "data_artifact",
                        "label": artifact,
                        "evidence_status": "reported_not_independently_verified",
                    })
                if direction == "input":
                    edges.append({
                        "source": artifact_id,
                        "target": process_id,
                        "type": "reported_input",
                        "status": "reported_not_independently_verified",
                    })
                    input_processes.setdefault(normalized, []).append(process_index)
                else:
                    edges.append({
                        "source": process_id,
                        "target": artifact_id,
                        "type": "reported_output",
                        "status": "reported_not_independently_verified",
                    })
                    output_processes.setdefault(normalized, []).append(process_index)

        if process.handoff_method == "manual_reentry":
            observations.append({
                "kind": "manual_handoff",
                "message": f"{process.activity} was reported to use manual re-entry at a data handoff.",
                "source": "user_entry",
            })
        if process.current_method in {"spreadsheet", "paper", "manual", "mixed"}:
            observations.append({
                "kind": "current_method",
                "message": f"{process.activity} was reported as {process.current_method.replace('_', ' ')}.",
                "source": "user_entry",
            })
        if process.adequacy == "needs_improvement":
            observations.append({
                "kind": "reported_pain_point",
                "message": f"The current {process.activity} workflow was marked as needing improvement.",
                "source": "user_entry",
            })

    for artifact, producers in output_processes.items():
        consumers = input_processes.get(artifact, [])
        if len(producers) > 1 or len(consumers) > 1:
            label = next(node["label"] for node in nodes if node["id"] == artifact_ids[artifact])
            observations.append({
                "kind": "shared_data_record",
                "message": (
                    f"{label} appears in multiple reported workflows; confirm whether it is a shared "
                    "record or separately re-entered."
                ),
                "source": "user_entry",
            })
        if producers and consumers:
            source_processes = [discovery.processes[index] for index in producers]
            target_processes = [discovery.processes[index] for index in consumers]
            if not any(source.activity == target.activity for source in source_processes for target in target_processes):
                handoffs.append({
                    "data": nodes[next(i for i, node in enumerate(nodes) if node["id"] == artifact_ids[artifact])]["label"],
                    "source_processes": [f"{item.department}: {item.activity}" for item in source_processes],
                    "target_processes": [f"{item.department}: {item.activity}" for item in target_processes],
                    "type": (
                        "reported_manual_reentry"
                        if any(item.handoff_method == "manual_reentry" for item in target_processes)
                        else "reported_data_handoff"
                    ),
                    "status": "reported_not_independently_verified",
                })

    missing_owners = sum(1 for item in nodes if item["type"] == "system" and not item["owner"])
    missing_owners += sum(1 for item in discovery.processes if not item.owner)
    target_actions = []
    for process in discovery.processes:
        if process.adequacy == "adequate":
            action = "KEEP"
            rationale = "The project team marked this workflow adequate; do not replace it only because of its current method."
        elif process.adequacy == "needs_improvement" and process.handoff_method == "manual_reentry" and len(process.system_names) >= 2:
            action = "INTEGRATE"
            rationale = "Assess whether a controlled, read-only interface can remove the reported re-entry between named systems."
        elif process.adequacy == "needs_improvement" and process.system_names:
            action = "CONFIGURE"
            rationale = "Review native configuration and import/export options in the named system before considering replacement."
        else:
            action = "REVIEW"
            rationale = "Current adequacy or required capability is not sufficiently described to select a change."
        target_actions.append({
            "process": process.activity,
            "department": process.department,
            "action": action,
            "rationale": rationale,
            "evidence_reference": process.evidence_reference,
            "status": "preliminary_candidate",
            "cost_status": "unknown",
            "vendor_selection": "not_performed",
            "implementation_status": "not_implemented",
            "review_required": True,
        })

    return {
        "schema_version": "as-is-architecture-1.0",
        "data_mode": discovery.data_mode,
        "context": {
            "company_name": discovery.company_name,
            "site_name": discovery.site_name,
            "business_model": discovery.business_model,
            "facility_count": discovery.facility_count,
            "product_lines": discovery.product_lines,
        },
        "provenance_label": (
            "Customer-entered data; not independently verified."
            if discovery.data_mode == "actual_customer"
            else "Preliminary planning inputs; not customer facts."
        ),
        "nodes": nodes,
        "edges": edges,
        "handoffs": handoffs,
        "observations": observations,
        "target_actions": target_actions,
        "target_architecture_status": "preliminary_candidates_not_approved",
        "coverage": {
            "reported_systems": len(system_ids),
            "reported_processes": len(discovery.processes),
            "unreferenced_processes": evidence_gaps,
            "records_without_owner": missing_owners,
        },
        "investment_recommendation": {
            "status": "not_generated",
            "reason": (
                "This discovery map does not evaluate implementation scope, vendor quotations, "
                "migration, integration feasibility, or lifecycle costs."
            ),
        },
        "limitations": [
            "The map contains only information entered by the project team.",
            "Reported system links and data handoffs are not verified integrations.",
            "Target actions are preliminary review candidates; no software purchase, integration, automation, savings, price or investment recommendation is generated.",
        ],
    }


_MODULE_RULES = (
    ("manufacturing_operations", "production_records", ("production", "work order", "throughput", "shift report", "yield")),
    ("procurement_supply_chain", "procurement_records", ("procurement", "purchase", "supplier", "rfq", "receiving")),
    ("inventory_warehouse", "inventory_records", ("inventory", "warehouse", "stores", "stock", "goods receipt", "dispatch")),
    ("finance_commercial", "finance_records", ("finance", "accounting", "invoice", "payable", "receivable", "cost ledger")),
    ("quality", "quality_records", ("quality", "inspection", "rejection", "test report", "non-conformance", "certificate")),
    ("maintenance", "maintenance_records", ("maintenance", "breakdown", "spare part", "equipment history")),
    ("energy_utilities", "energy_records", ("energy", "electricity", "utility", "fuel", "water", "steam", "compressed air")),
    ("workforce_administration", "workforce_records", ("workforce", "attendance", "hr", "work allocation")),
    ("intelligence_reporting", "management_reporting", ("management report", "analytics", "kpi", "profitability", "dashboard")),
    ("document_approval", "document_approval_records", ("document", "approval", "approver", "evidence register")),
)

_ALLOWED_TARGET_ACTIONS = {"KEEP", "INTEGRATE", "CONFIGURE", "BUY", "BUILD", "AUTOMATE", "REPLACE", "RETIRE", "REVIEW"}


def build_target_operating_system(
    discovery: OperatingSystemDiscoveryRequest,
    as_is_architecture: dict | None = None,
) -> dict:
    """Create reviewable capability requirements without inventing products or connections."""
    as_is = as_is_architecture or build_as_is_architecture(discovery)
    actions = as_is.get("target_actions", [])
    module_requirements: dict[str, dict] = {}
    process_decisions: list[dict] = []

    for index, process in enumerate(discovery.processes):
        source_action = actions[index] if index < len(actions) else {}
        action = source_action.get("action", "REVIEW")
        if action not in _ALLOWED_TARGET_ACTIONS:
            action = "REVIEW"
        process_text = " ".join(
            [process.department, process.activity, *process.inputs, *process.outputs, *process.pain_points]
        ).casefold()
        matched_modules = [
            (domain, module)
            for domain, module, keywords in _MODULE_RULES
            if any(keyword in process_text for keyword in keywords)
        ]
        if not matched_modules:
            matched_modules = [("cross_functional", "workflow_register")]

        process_reference = f"{process.department}: {process.activity}"
        process_decisions.append({
            "process": process.activity,
            "department": process.department,
            "action": action,
            "rationale": source_action.get(
                "rationale",
                "Insufficient evidence to select a software or implementation change; review with the process owner.",
            ),
            "current_systems": process.system_names,
            "evidence_reference": process.evidence_reference,
            "owner": process.owner,
            "status": "preliminary_candidate",
            "review_required": True,
            "vendor_selection": "not_performed",
            "implementation_status": "not_implemented",
            "cost_status": "unknown",
        })
        for domain, module in matched_modules:
            item = module_requirements.setdefault(module, {
                "module_id": module,
                "domain": domain,
                "required_for": [],
                "process_actions": [],
                "capability_status": "derived_from_reported_process_description",
                "software_product": None,
                "vendor_selection": "not_performed",
                "pricing_status": "quotation_required",
                "deployment_status": "not_implemented",
                "review_required": True,
            })
            item["required_for"].append(process_reference)
            item["process_actions"].append(action)

    for item in module_requirements.values():
        distinct_actions = set(item["process_actions"])
        item["action"] = next(iter(distinct_actions)) if len(distinct_actions) == 1 else "REVIEW"
        item["rationale"] = (
            "Capability is included because it is explicitly described by a reported business process. "
            "Confirm scope and existing-system coverage with the process owner before selecting software."
        )

    systems_by_category: dict[str, list[str]] = {}
    for system in discovery.systems:
        systems_by_category.setdefault(system.category, []).append(system.name)

    handoffs = []
    for item in as_is.get("handoffs", []):
        handoffs.append({
            **item,
            "source_systems": sorted({
                name
                for process in discovery.processes
                if f"{process.department}: {process.activity}" in item.get("source_processes", [])
                for name in process.system_names
            }),
            "destination_systems": sorted({
                name
                for process in discovery.processes
                if f"{process.department}: {process.activity}" in item.get("target_processes", [])
                for name in process.system_names
            }),
            "field_mapping": "Record-level only; field names and units were not supplied.",
            "authentication": "Not configured. Never place credentials in this package.",
            "error_handling": "Define retry, rejection queue and alert owner before implementation.",
            "reconciliation": "Define source-to-destination count and total checks before implementation.",
            "security_requirements": [
                "Document authorized scope and use a least-privilege identity.",
                "Begin read-only; do not write to PLCs or control systems.",
                "Store credentials in an approved secrets manager, not project records or spreadsheets.",
            ],
            "implementation_status": "specification_only",
            "cost_status": "quotation_required",
        })

    return {
        "schema_version": "target-operating-system-1.0",
        "status": "preliminary_candidates_not_approved",
        "provenance_label": as_is.get("provenance_label"),
        "context": as_is.get("context", {}),
        "existing_systems_by_category": systems_by_category,
        "business_modules": list(module_requirements.values()),
        "process_decisions": process_decisions,
        "integration_specifications": handoffs,
        "software_selection": {
            "status": "not_performed",
            "catalogue_status": "no_sourced_software_catalogue_configured",
            "existing_systems": [system.model_dump(mode="json") for system in discovery.systems],
            "vendor_candidates": [],
            "pricing_status": "quotation_required",
            "reason": (
                "No verified requirements-to-product fit, regional support, licensing, implementation "
                "scope or source-backed vendor pricing is available. Existing products are not replaced "
                "or supplemented solely because they were reported."
            ),
        },
        "industrial_technology": {
            "status": "not_proposed_without_site_evidence",
            "components": [],
            "reason": (
                "No PLC, SCADA, sensor, meter, network or protocol change is inferred from business "
                "process names. Use a reviewed IT/OT study and site authorization for those decisions."
            ),
        },
        "machine_learning": build_ml_readiness(discovery, module_requirements.values()),
        "limitations": [
            "Capabilities are derived only from customer-entered process descriptions and are not an approved software bill of materials.",
            "Vendor selection, compatibility, licensing, implementation cost and deployment are not established.",
            "Integration specifications are record-level planning only; field mappings, credentials, connection tests and synchronization are not configured.",
            "No ML model is trained or validated by this package.",
            "Physical automation and safety-critical changes require qualified engineering approval; direct PLC control is not provided.",
        ],
    }


def build_ml_readiness(discovery: OperatingSystemDiscoveryRequest, modules=None) -> dict:
    module_ids = {item["module_id"] for item in (modules or [])}
    task_map = (
        ("production_records", "Production throughput and yield", "Measured, timestamped production inputs and accepted outputs"),
        ("inventory_records", "Inventory requirements", "Dated inventory balances, receipts, issues and demand"),
        ("quality_records", "Quality and rejection risk", "Labeled inspection outcomes linked to product, process and operating conditions"),
        ("maintenance_records", "Maintenance risk", "Timestamped equipment history, failures and completed maintenance"),
        ("energy_records", "Energy consumption", "Meter readings aligned to production, operating hours and utility tariffs"),
    )
    tasks = [
        {
            "task": label,
            "status": "not_evaluated",
            "candidate_data_requirements": requirements,
            "training": "not_performed",
            "validation": "not_performed",
            "metrics": None,
            "promotion": "not_eligible",
        }
        for module_id, label, requirements in task_map
        if module_id in module_ids
    ]
    return {
        "status": "not_trained_or_validated",
        "data_mode": discovery.data_mode,
        "tasks": tasks,
        "gates": [
            "Obtain authorized, real, quality-checked records with a documented target and feature lineage.",
            "Prevent site and time leakage with independent temporal and site holdouts where applicable.",
            "Compare suitable candidates against simple baselines using business-relevant metrics and error costs.",
            "Require independent review and an explicit human promotion decision before operational use.",
        ],
        "synthetic_data_policy": "Synthetic demo data is never evidence of customer model accuracy or production eligibility.",
    }
