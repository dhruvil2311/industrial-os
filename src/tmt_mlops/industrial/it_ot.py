from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class TechnologyRequirement(BaseModel):
    component_type: Literal["plc", "hmi", "scada", "historian", "sensors", "energy_meter",
                            "camera", "edge_gateway", "network", "mes", "erp", "cmms",
                            "qms", "database", "cloud", "cybersecurity"]
    process_stage: str = Field(min_length=1, max_length=160)
    action: Literal["retain", "integrate", "upgrade", "replace", "remove", "add"] = "add"
    existing_system: str | None = Field(default=None, max_length=200)
    protocol: Literal["opcua", "mqtt", "modbus", "profinet", "ethernetip"] | None = None
    read_only: bool = True
    initial_cost: float | None = Field(default=None, ge=0)
    recurring_cost: float | None = Field(default=None, ge=0)
    source_reference: str | None = Field(default=None, max_length=500)


class ITOTArchitectureRequest(BaseModel):
    existing_factory: bool = False
    requirements: list[TechnologyRequirement] = Field(default_factory=list, max_length=100)
    include_database: bool = True
    include_cybersecurity: bool = True


def generate_it_ot_architecture(request: ITOTArchitectureRequest) -> dict:
    components = []
    for requirement in request.requirements:
        justification = (
            "Read-only acquisition and approved integration are required for the stated process stage."
            if requirement.read_only
            else "An integration scope is required; direct control remains separately authorized."
        )
        components.append({
            "component_type": requirement.component_type,
            "process_stage": requirement.process_stage,
            "action": requirement.action,
            "existing_system": requirement.existing_system,
            "what_it_does": f"Provides {requirement.component_type.replace('_', ' ')} capability for {requirement.process_stage}.",
            "why_needed": justification,
            "required_input": "Approved data points and interface specification",
            "integrates_with": "Read-only historian/edge boundary or approved enterprise system",
            "protocol": requirement.protocol,
            "read_only": requirement.read_only,
            "initial_cost": requirement.initial_cost,
            "recurring_cost": requirement.recurring_cost,
            "maintenance_and_replacement": "Maintain by user-approved lifecycle plan; replacement remains engineering-reviewed.",
            "technical_dependencies": ["Network segmentation", "Credentialed access", "Backup and logging"],
            "source_reference": requirement.source_reference,
            "validation_status": "external_validation_required",
        })
    if request.include_database:
        components.append({
            "component_type": "database", "process_stage": "All stages", "action": "add",
            "what_it_does": "Stores time-series evidence and immutable engineering records.",
            "why_needed": "Required for traceable evidence, backup and audit.",
            "required_input": "Approved schema and retention policy",
            "integrates_with": "Historian and analytics services",
            "protocol": None, "read_only": True, "initial_cost": None, "recurring_cost": None,
            "maintenance_and_replacement": "Patch, backup and restore per operations policy.",
            "technical_dependencies": ["Encryption", "Access control", "Retention"],
            "source_reference": None, "validation_status": "external_validation_required",
        })
    if request.include_cybersecurity:
        components.append({
            "component_type": "cybersecurity", "process_stage": "Whole site", "action": "add",
            "what_it_does": "Defines network zones and industrial access controls.",
            "why_needed": "Limits impact and prevents unauthorized OT changes.",
            "required_input": "Network inventory and risk assessment",
            "integrates_with": "PLC, SCADA, edge, historian and enterprise networks",
            "protocol": None, "read_only": True, "initial_cost": None, "recurring_cost": None,
            "maintenance_and_replacement": "Continuous patching and incident review.",
            "technical_dependencies": ["Segmentation", "MFA", "Logging", "Backup", "Fail-safe behavior"],
            "source_reference": None, "validation_status": "external_validation_required",
        })
    return {
        "architecture_status": "preliminary_screening",
        "existing_factory": request.existing_factory,
        "components": components,
        "security": {
            "network_segmentation": "Separate enterprise, OT and control zones.",
            "read_only_acquisition": True,
            "protocol_requirements": "OPC UA, MQTT or approved industrial protocol with explicit scope.",
            "authentication": "Unique identities and MFA for privileged enterprise access.",
            "access_control": "Least privilege and deny-by-default.",
            "data_retention": "Customer-defined retention and secure deletion.",
            "backup": "Encrypted backups with restore testing.",
            "logging": "Centralized tamper-resistant audit and security logs.",
            "fail_safe_behavior": "Loss of connection must not alter plant control logic.",
        },
        "limitations": [
            "No direct machinery control is implemented.",
            "PLC/SCADA integration requires separate industrial authorization and testing.",
            "Costs and interfaces remain source/evidence-gated.",
        ],
    }
