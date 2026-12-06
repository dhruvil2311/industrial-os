from __future__ import annotations

import itertools
import math
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from tmt_mlops.industrial.steel_rolling import EquipmentInput, RollingCase, calculate_rolling


class ScenarioGenerationRequest(BaseModel):
    objective: Literal["minimum_capex", "minimum_screened_tco", "balanced", "modular"] = "balanced"
    investment_ceiling: float | None = Field(default=None, ge=0)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    max_candidates: int = Field(default=8, ge=1, le=8)


CAPACITY_UNITS = {"t/h", "t/hour", "tonne/hour", "tonnes/hour", "metric_ton/hour"}


def _case_with_changes(base: RollingCase, changes: list[dict]) -> RollingCase:
    equipment = list(base.equipment)
    for change in changes:
        stage = change["stage"]
        catalog = change["catalog"]
        action = change["action"]
        if action == "replace":
            equipment = [item for item in equipment if not item.process_stage or item.process_stage.casefold() != stage.casefold()]
        for unit_index in range(change["quantity"]):
            price = catalog.get("purchase_price")
            install = catalog.get("installation_cost")
            equipment.append(EquipmentInput(
                name=f"{catalog['name']} ({unit_index + 1})", process_stage=stage, units=1,
                rated_t_per_hour=catalog["rated_capacity"], availability=catalog["availability_fraction"],
                connected_kw=catalog.get("connected_kw"),
                annual_maintenance_cost=catalog.get("maintenance_requirements", {}).get("annual_cost"),
                capex=(price or 0) + (install or 0) if price is not None and install is not None else None,
            ))
    return base.model_copy(update={"equipment": equipment})


def _check_utilities(catalog: dict, energy_input: dict | None, total_connected_kw: float | None) -> list[str]:
    missing: list[str] = []
    if catalog.get("connected_kw") is None:
        missing.append("Equipment connected electrical load is unknown")
    if not catalog.get("utility_scope_confirmed"):
        missing.append("Catalogue utility scope has not been confirmed")
    if not catalog.get("physical_requirements_reviewed"):
        missing.append("Catalogue physical requirements have not been reviewed")
    if catalog.get("connected_kw") is not None:
        if energy_input is None:
            missing.append("No project meter/contract-demand study is available")
        else:
            connections = energy_input.get("electricity_connections", [])
            demand = sum((item.get("contract_demand_kw") or 0) for item in connections)
            if not connections or any(item.get("contract_demand_kw") is None for item in connections):
                missing.append("Contract demand is missing")
            elif demand < total_connected_kw:
                missing.append(f"Electrical demand {demand:g} kW is below proposed connected load {total_connected_kw:g} kW")

    if catalog.get("fuel_requirements") or catalog.get("utility_requirements"):
        if energy_input is None:
            missing.append("No project energy/utility study is available")
        else:
            for name, requirement in catalog.get("fuel_requirements", {}).items():
                if not isinstance(requirement, dict) or not {"annual_consumption", "purchase_unit"} <= requirement.keys():
                    missing.append(f"Fuel requirement '{name}' lacks annual quantity or unit")
                    continue
                matches = [item for item in energy_input.get("fuels", [])
                           if item.get("name", "").casefold() == name.casefold() and
                           item.get("purchase_unit", "").casefold() == requirement["purchase_unit"].casefold()]
                if not matches or sum(item.get("annual_consumption", 0) for item in matches) < requirement["annual_consumption"]:
                    missing.append(f"Required fuel '{name}' is not evidenced in sufficient annual quantity")
            for name, requirement in catalog.get("utility_requirements", {}).items():
                if not isinstance(requirement, dict) or not {"annual_quantity", "unit"} <= requirement.keys():
                    missing.append(f"Utility requirement '{name}' lacks annual quantity or unit")
                    continue
                matches = [item for item in energy_input.get("utilities", [])
                           if (item.get("name", "").casefold() == name.casefold() or
                               item.get("utility_type", "").casefold() == name.casefold()) and
                           item.get("unit", "").casefold() == requirement["unit"].casefold()]
                if not matches or sum(item.get("annual_quantity", 0) for item in matches) < requirement["annual_quantity"]:
                    missing.append(f"Required utility '{name}' is not evidenced in sufficient annual quantity")
    return missing


def _site_gaps(catalog: dict, project_profile: dict) -> list[str]:
    requirements = catalog.get("physical_requirements", {})
    if not requirements:
        return []
    site = project_profile.get("site_constraints", {})
    translations = {
        "floor_area_m2": ("available_floor_area_m2", "requires at least"),
        "minimum_clear_height_m": ("clear_height_m", "requires clear height"),
        "maximum_floor_load_kg_m2": ("floor_load_limit_kg_m2", "floor load limit must be at least"),
        "foundation_load_kN": ("foundation_capacity_kN", "foundation capacity must be at least"),
    }
    missing = []
    for key, required in requirements.items():
        mapping = translations.get(key)
        if mapping is None:
            missing.append(f"No compatibility rule exists for site requirement '{key}'")
            continue
        site_key, _ = mapping
        available = site.get(site_key)
        if available is None:
            missing.append(f"Site input '{site_key}' is unknown")
        elif available < required:
            missing.append(f"Site constraint '{site_key}' is below the equipment requirement")
    return missing


def generate_alternatives(
    baseline: RollingCase,
    catalogue: list[dict],
    request: ScenarioGenerationRequest,
    *,
    project_mode: str,
    project_profile: dict | None = None,
    energy_input: dict | None = None,
) -> dict:
    """Generate only catalogue-backed capacity alternatives; unresolved engineering gates stay conditional."""
    profile = project_profile or {}
    baseline_result = calculate_rolling(baseline)
    candidate_rows = [{
        "candidate_id": str(uuid.uuid4()), "name": "Retain current configuration",
        "kind": "retain_existing", "status": "conditional" if not baseline_result["capacity_feasible"] else "conditional",
        "case": baseline.model_dump(mode="json"), "calculation": baseline_result,
        "modifications": [], "capex": 0.0, "annual_opex": baseline_result["annual_opex"],
        "constraints": ["Current route model is screening-only; product quality and process validation are not encoded."],
        "rankable": False, "score": None,
    }]
    if project_mode not in {"existing", "greenfield"}:
        raise ValueError("Unsupported project mode")
    if request.currency_code is not None and request.currency_code != baseline.currency_code:
        raise ValueError("The investment ceiling currency must match the saved project currency")
    stages = baseline_result["process_stages"] if baseline.process_stages else []
    gaps = [stage for stage in stages if stage["required_stage_rate_t_per_hour"] is not None and
            stage["installed_rate_t_per_hour"] + 1e-9 < stage["required_stage_rate_t_per_hour"]]
    if not gaps:
        return {
            "generation_status": "no_capacity_upgrade_needed",
            "objective": request.objective, "currency_code": baseline.currency_code,
            "candidates": candidate_rows,
            "skipped_opportunities": [
                {"area": "capacity", "reason": "No stage capacity shortfall was found in the saved screening case."},
                {"area": "energy", "reason": "Energy alternatives require reviewed equipment energy-performance data and a complete meter/utility boundary."},
                {"area": "automation", "reason": "Automation/software assets and integration requirements are not modeled in the project schema."},
            ],
            "limitations": ["This deterministic generator changes only stage-mapped production equipment using organization catalogue records.",
                            "A capacity pass is not engineering feasibility; quality, materials, utilities, site and process validation remain explicit gates."],
        }

    matching_by_stage: list[list[tuple[dict, str, int]]] = []
    skipped: list[dict] = []
    for stage in gaps:
        stage_name = stage["name"]
        required = stage["required_stage_rate_t_per_hour"]
        matches = []
        for item in sorted(catalogue, key=lambda record: (record.get("name", "").casefold(), record.get("id", ""))):
            if (item.get("validation_status") != "engineer_reviewed" or
                    item.get("validation_reviewer") is None or not item.get("technical_source") or
                    item.get("availability_fraction") is None or
                    item.get("capacity_unit", "").casefold() not in CAPACITY_UNITS or
                    "steel_re_rolling" not in item.get("applicable_routes", []) or
                    stage_name.casefold() not in {name.casefold() for name in item.get("applicable_stages", [])}):
                continue
            per_unit = item["rated_capacity"] * item["availability_fraction"]
            if per_unit <= 0:
                continue
            quantity = math.ceil(max(0, required - stage["installed_rate_t_per_hour"]) / per_unit)
            if quantity <= 0:
                continue
            matches.append((item, "add_parallel", quantity))
            if item.get("rated_capacity", 0) * item["availability_fraction"] >= required:
                replace_quantity = math.ceil(required / per_unit)
                matches.append((item, "replace_stage", replace_quantity))
        if not matches:
            skipped.append({"area": f"stage:{stage_name}",
                            "reason": "No engineer-reviewed catalogue item has a matching route, stage, t/hour rating and reviewed availability."})
        matching_by_stage.append(matches[:4])

    if any(not options for options in matching_by_stage):
        return {
            "generation_status": "insufficient_catalogue_data", "objective": request.objective,
            "currency_code": baseline.currency_code, "candidates": candidate_rows,
            "skipped_opportunities": skipped + [
                {"area": "energy", "reason": "Energy alternatives require reviewed equipment energy-performance data."},
                {"area": "automation", "reason": "No sourced organization technology catalogue is configured."},
            ],
            "limitations": ["No upgrade candidate was fabricated. Add reviewed catalogue data for every capacity-constrained stage."],
        }

    for combination in itertools.islice(itertools.product(*matching_by_stage), request.max_candidates):
        changes = [{"stage": stage["name"], "catalog": item, "action": action, "quantity": quantity}
                   for stage, (item, action, quantity) in zip(gaps, combination, strict=True)]
        proposed = _case_with_changes(baseline, changes)
        result = calculate_rolling(proposed)
        modifications = []
        constraints = []
        total_capex = 0.0
        capex_complete = True
        for change in changes:
            item = change["catalog"]
            old_items = [e for e in baseline.equipment if e.process_stage and e.process_stage.casefold() == change["stage"].casefold()]
            purchase, install = item.get("purchase_price"), item.get("installation_cost")
            price_known = (purchase is not None and install is not None and
                           item.get("currency_code") == baseline.currency_code and
                           item.get("price_date") and item.get("price_source"))
            if price_known:
                total_capex += (purchase + install) * change["quantity"]
            else:
                capex_complete = False
            total_connected = (
                sum((e.connected_kw or 0) * e.units for e in baseline.equipment) +
                ((item.get("connected_kw") or 0) * change["quantity"])
            )
            constraints.extend(_check_utilities(item, energy_input, total_connected))
            constraints.extend(_site_gaps(item, profile))
            if not all(profile.get(key) for key in (
                "material_supply_confirmed", "material_supply_evidence", "material_supply_reviewer", "material_supply_review_date",
            )):
                constraints.append("Feedstock supply/quality requires a confirmed source, reviewer and review date.")
            if not all(profile.get(key) for key in (
                "product_quality_confirmed", "product_quality_evidence", "product_quality_reviewer", "product_quality_review_date",
            )):
                constraints.append("Product grade equivalence requires a confirmed specification, reviewer and review date.")
            if item.get("physical_requirements") and not all(profile.get(key) for key in (
                "site_constraints_confirmed", "site_constraints_evidence", "site_constraints_reviewer", "site_constraints_review_date",
            )):
                constraints.append("Site fit requires confirmed constraint evidence, reviewer and review date.")
            if item.get("utility_requirements") and not energy_input:
                constraints.append("Project energy/utility profile is unavailable.")
            modifications.append({
                "component_id": item.get("id"), "component_name": item["name"], "process_stage": change["stage"],
                "action": "add_parallel" if change["action"] == "add_parallel" else "replace_stage",
                "existing_state": [{"name": e.name, "units": e.units, "rated_t_per_hour": e.rated_t_per_hour,
                                    "availability": e.availability} for e in old_items],
                "proposed_state": {"name": item["name"], "units": change["quantity"],
                                   "rated_t_per_hour": item["rated_capacity"],
                                   "availability": item["availability_fraction"]},
                "technical_justification": f"Add reviewed {item['name']} capacity at {change['stage']} to address the saved stage-rate shortfall.",
                "capex": (purchase + install) * change["quantity"] if price_known else None,
                "capex_source": item.get("price_source") if price_known else None,
                "annual_opex_impact": None,
                "production_impact_t_per_year": round(result["capacity_t_per_year"] - baseline_result["capacity_t_per_year"], 2),
                "utility_impact": item.get("utility_requirements", {}),
                "engineering_constraints": constraints,
                "evidence_requirements": ["Confirm equipment compatibility and foundation/site fit.",
                                          "Confirm materials and product-grade requirements.",
                                          "Confirm utility capacity and production performance."],
            })
        if not result["capacity_feasible"]:
            status = "infeasible"
            constraints.append("Calculated stage capacity remains below the accepted-output target.")
        elif constraints or not capex_complete or result["annual_opex"] is None:
            status = "conditional"
            if not capex_complete:
                constraints.append("Sourced purchase and installation prices in the project currency are required.")
            if result["annual_opex"] is None:
                constraints.append("Complete annual OPEX inputs are required to quantify operating economics.")
        else:
            status = "feasible"
        if request.investment_ceiling is not None:
            if not capex_complete:
                constraints.append("Budget compliance is unknown until all proposed CAPEX has a sourced price.")
                status = "conditional" if status != "infeasible" else status
            elif total_capex > request.investment_ceiling:
                status = "infeasible"
                constraints.append("Sourced initial investment exceeds the user-entered investment ceiling.")
        capex_result = total_capex if capex_complete else None
        annual_opex = result["annual_opex"]
        tco = capex_result + annual_opex * 10 if capex_result is not None and annual_opex is not None else None
        candidate_rows.append({
            "candidate_id": str(uuid.uuid4()),
            "name": f"{project_mode.title()} · " + " + ".join(change["catalog"]["name"] for change in changes),
            "kind": "catalogue_backed_capacity_upgrade", "status": status,
            "case": proposed.model_dump(mode="json"), "calculation": result,
            "modifications": modifications, "capex": capex_result,
            "annual_opex": annual_opex, "screened_tco_10y": tco,
            "constraints": sorted(set(constraints)),
            "rankable": False, "score": None,
        })

    rankable_rows = [row for row in candidate_rows[1:] if row["status"] == "feasible" and
                     row.get("capex") is not None and row.get("annual_opex") is not None]
    if rankable_rows:
        min_capex, max_capex = min(row["capex"] for row in rankable_rows), max(row["capex"] for row in rankable_rows)
        min_opex, max_opex = min(row["annual_opex"] for row in rankable_rows), max(row["annual_opex"] for row in rankable_rows)
        min_units = min(sum(change["proposed_state"]["units"] for change in row["modifications"]) for row in rankable_rows)
        for row in rankable_rows:
            normalized_capex = (row["capex"] - min_capex) / max(max_capex - min_capex, 1)
            normalized_opex = (row["annual_opex"] - min_opex) / max(max_opex - min_opex, 1)
            unit_count = sum(change["proposed_state"]["units"] for change in row["modifications"])
            row["score"] = {
                "minimum_capex": row["capex"],
                "minimum_screened_tco": row["capex"] + row["annual_opex"] * 10,
                "balanced": normalized_capex + normalized_opex,
                "modular": (unit_count - min_units) * 1_000_000 + row["capex"],
            }[request.objective]
            row["rankable"] = True
        rankable_rows.sort(key=lambda row: row["score"])
        for rank, row in enumerate(rankable_rows, 1):
            row["rank"] = rank

    return {
        "generation_status": "candidates_generated" if len(candidate_rows) > 1 else "insufficient_catalogue_data",
        "objective": request.objective, "currency_code": baseline.currency_code,
        "baseline_input_revision": None,
        "candidates": candidate_rows,
        "skipped_opportunities": skipped + [
            {"area": "energy", "reason": "No quantified energy architecture candidate is generated without source-backed consumption, tariffs and efficiency data."},
            {"area": "automation", "reason": "The product has no sourced PLC/SCADA/MES/ERP catalogue or integration-compatibility model."},
        ],
        "score_method": ("CAPEX and annual OPEX are normalized across the generated feasible candidate set and weighted equally."
                         if request.objective == "balanced" else None),
        "limitations": ["Only capacity alternatives backed by engineer-reviewed organization catalogue records are generated.",
                        "The ten-year screened TCO uses CAPEX plus constant annual OPEX; it is a candidate-ordering metric, not lifecycle finance.",
                        "A candidate marked feasible passes only coded capacity, evidence and supplied site/utility constraints; qualified engineering approval is still required."],
    }
