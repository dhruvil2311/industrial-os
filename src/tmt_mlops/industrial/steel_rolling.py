from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class MaterialInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    grade: str | None = None
    consumption_t_per_t_accepted: float = Field(gt=0)
    landed_price_per_t: float | None = Field(default=None, ge=0)
    evidence: Literal["customer_actual", "vendor_quote", "benchmark", "assumption"]


class ProcessStageInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    yield_fraction: float = Field(gt=0, le=1)
    loss_category: Literal["scale", "crop", "scrap", "rework", "rejection", "unspecified"] = "unspecified"
    recoverable_fraction: float | None = Field(default=None, ge=0, le=1)


class EquipmentInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    process_stage: str | None = None
    units: int = Field(ge=1)
    rated_t_per_hour: float = Field(gt=0)
    availability: float = Field(gt=0, le=1)
    connected_kw: float | None = Field(default=None, ge=0)
    annual_maintenance_cost: float | None = Field(default=None, ge=0)
    capex: float | None = Field(default=None, ge=0)


class RollingCase(BaseModel):
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    accepted_output_t_per_year: float = Field(gt=0)
    operating_days: int = Field(ge=1, le=366)
    shifts_per_day: int = Field(ge=1, le=4)
    hours_per_shift: float = Field(gt=0, le=24)
    utilization: float = Field(gt=0, le=1)
    yield_fraction: float | None = Field(default=None, gt=0, le=1)
    process_stages: list[ProcessStageInput] = Field(default_factory=list)
    electricity_kwh_per_t_accepted: float | None = Field(default=None, ge=0)
    electricity_price_per_kwh: float | None = Field(default=None, ge=0)
    annual_fuel_cost: float | None = Field(default=None, ge=0)
    annual_labor_cost: float | None = Field(default=None, ge=0)
    annual_other_opex: float | None = Field(default=None, ge=0)
    annual_fixed_maintenance: float | None = Field(default=None, ge=0)
    working_capital_days: int | None = Field(default=None, ge=0, le=365)
    materials: list[MaterialInput] = Field(min_length=1)
    equipment: list[EquipmentInput] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_process_model(self):
        if not self.process_stages and self.yield_fraction is None:
            raise ValueError("Enter an overall yield or stage-specific yields")
        names = [stage.name.casefold() for stage in self.process_stages]
        if len(names) != len(set(names)):
            raise ValueError("Process stage names must be unique")
        if self.process_stages:
            equipment_stages = {item.process_stage.casefold() for item in self.equipment if item.process_stage}
            missing = [stage.name for stage in self.process_stages if stage.name.casefold() not in equipment_stages]
            if missing:
                raise ValueError(f"Each process stage needs mapped equipment: {', '.join(missing)}")
        return self


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    mode: Literal["existing", "greenfield"]
    industry: str = "Metals and steel"
    route: str = "steel_re_rolling"
    location: str | None = None


def calculate_rolling(case: RollingCase) -> dict:
    """Deterministic screening from explicit case inputs; no benchmark coefficients are inserted."""
    stage_yields = [stage.yield_fraction for stage in case.process_stages]
    calculated_yield = 1.0
    for stage_yield in stage_yields:
        calculated_yield *= stage_yield
    effective_yield = calculated_yield if stage_yields else case.yield_fraction
    if effective_yield is None:
        raise ValueError("Enter an overall yield or stage-specific yields")

    accepted = case.accepted_output_t_per_year
    required_feed = accepted / effective_yield
    scheduled_hours = case.operating_days * case.shifts_per_day * case.hours_per_shift
    productive_hours = scheduled_hours * case.utilization
    required_rate = accepted / productive_hours
    stage_results: list[dict] = []
    if case.process_stages:
        entering = required_feed
        downstream_yield = 1.0
        stage_yield_after = [1.0] * len(case.process_stages)
        for idx in range(len(case.process_stages) - 2, -1, -1):
            downstream_yield = case.process_stages[idx + 1].yield_fraction * downstream_yield
            stage_yield_after[idx] = downstream_yield
        stage_capacities = []
        for idx, stage in enumerate(case.process_stages):
            leaving = entering * stage.yield_fraction
            machines = [e for e in case.equipment if e.process_stage and e.process_stage.casefold() == stage.name.casefold()]
            rate = sum(e.units * e.rated_t_per_hour * e.availability for e in machines)
            effective_annual_accepted = rate * productive_hours * stage_yield_after[idx]
            required_stage_rate = accepted / (productive_hours * stage_yield_after[idx])
            recoverable = (entering - leaving) * stage.recoverable_fraction if stage.recoverable_fraction is not None else None
            stage_results.append({
                "sequence": idx + 1, "name": stage.name, "input_t_per_year": round(entering, 3),
                "output_t_per_year": round(leaving, 3), "loss_t_per_year": round(entering - leaving, 3),
                "loss_category": stage.loss_category, "recoverable_loss_t_per_year": round(recoverable, 3) if recoverable is not None else None,
                "mapped_equipment": [e.name for e in machines], "installed_rate_t_per_hour": round(rate, 3),
                "required_stage_rate_t_per_hour": round(required_stage_rate, 3),
                "accepted_capacity_t_per_year": round(effective_annual_accepted, 2),
            })
            stage_capacities.append(effective_annual_accepted)
            entering = leaving
        bottleneck_idx = min(range(len(stage_capacities)), key=stage_capacities.__getitem__)
        annual_capacity = stage_capacities[bottleneck_idx]
        bottleneck = case.process_stages[bottleneck_idx].name
        bottleneck_rate = stage_results[bottleneck_idx]["installed_rate_t_per_hour"]
        mode = "stage_based_screening"
    else:
        equipment_rates = [e.units * e.rated_t_per_hour * e.availability for e in case.equipment]
        bottleneck_idx = min(range(len(equipment_rates)), key=equipment_rates.__getitem__)
        bottleneck_rate = equipment_rates[bottleneck_idx]
        annual_capacity = bottleneck_rate * productive_hours
        bottleneck = case.equipment[bottleneck_idx].name
        mode = "aggregate_screening"
        for idx, equipment in enumerate(case.equipment):
            stage_results.append({
                "sequence": idx + 1, "name": equipment.process_stage or equipment.name,
                "input_t_per_year": None, "output_t_per_year": None, "loss_t_per_year": None,
                "loss_category": "not_modelled", "recoverable_loss_t_per_year": None,
                "mapped_equipment": [equipment.name], "installed_rate_t_per_hour": round(equipment_rates[idx], 3),
                "required_stage_rate_t_per_hour": None, "accepted_capacity_t_per_year": round(equipment_rates[idx] * productive_hours, 2),
            })

    material_cost = sum(accepted * item.consumption_t_per_t_accepted * item.landed_price_per_t
                        for item in case.materials if item.landed_price_per_t is not None)
    material_cost_complete = all(item.landed_price_per_t is not None for item in case.materials)
    entered_bom_feed = accepted * sum(item.consumption_t_per_t_accepted for item in case.materials)
    mass_balance_variance = entered_bom_feed - required_feed
    mass_balance_discrepancy = abs(mass_balance_variance) > max(required_feed * 0.001, 0.01)
    yield_consistency_gap = (case.yield_fraction is not None and case.process_stages
                             and abs(case.yield_fraction - effective_yield) > 0.001)
    electricity_cost = accepted * (case.electricity_kwh_per_t_accepted or 0) * (case.electricity_price_per_kwh or 0)
    electricity_cost_known = (case.electricity_kwh_per_t_accepted is not None and
                              (case.electricity_kwh_per_t_accepted == 0 or case.electricity_price_per_kwh is not None))
    maintenance_values = [case.annual_fixed_maintenance, *(item.annual_maintenance_cost for item in case.equipment)]
    maintenance_complete = all(value is not None for value in maintenance_values)
    maintenance = sum(value or 0 for value in maintenance_values)
    other_costs = [case.annual_fuel_cost, case.annual_labor_cost, case.annual_other_opex]
    cost_inputs_complete = (material_cost_complete and electricity_cost_known and maintenance_complete
                            and all(value is not None for value in other_costs))
    annual_opex = (material_cost + electricity_cost + sum(value or 0 for value in other_costs) + maintenance
                   if cost_inputs_complete else None)
    capex_values = [equipment.capex for equipment in case.equipment]
    capex = sum(value for value in capex_values if value is not None) if all(value is not None for value in capex_values) else None
    working_capital = (annual_opex * case.working_capital_days / 365
                       if annual_opex is not None and case.working_capital_days is not None else None)
    losses = sum(stage["loss_t_per_year"] or 0 for stage in stage_results)
    equipment_schedule = [{
        "equipment": item.name, "process_stage": item.process_stage,
        "quantity": item.units, "rated_capacity_t_per_hour_per_unit": item.rated_t_per_hour,
        "effective_capacity_t_per_hour": round(item.units * item.rated_t_per_hour * item.availability, 3),
        "availability_fraction": item.availability, "connected_kw": item.connected_kw,
        "annual_maintenance_cost": item.annual_maintenance_cost, "capex": item.capex,
        "price_status": "customer_entered" if item.capex is not None else "quotation_required",
    } for item in case.equipment]
    material_schedule = [{
        "material": item.name, "grade": item.grade,
        "quantity_t_per_year": round(accepted * item.consumption_t_per_t_accepted, 3),
        "consumption_t_per_accepted_t": item.consumption_t_per_t_accepted,
        "landed_price_per_t": item.landed_price_per_t,
        "annual_cost": round(accepted * item.consumption_t_per_t_accepted * item.landed_price_per_t, 2)
                       if item.landed_price_per_t is not None else None,
        "evidence": item.evidence,
    } for item in case.materials]

    return {
        "route": "steel_re_rolling", "calculation_version": "steel-rolling-screening-0.2.0",
        "calculation_mode": mode, "currency_code": case.currency_code,
        "accepted_output_t_per_year": accepted, "effective_yield_fraction": round(effective_yield, 6),
        "required_feed_t_per_year": round(required_feed, 3), "bom_input_t_per_year": round(entered_bom_feed, 3),
        "mass_balance_variance_t_per_year": round(mass_balance_variance, 3),
        "mass_balance_discrepancy": mass_balance_discrepancy,
        "stage_loss_t_per_year": round(losses, 3) if case.process_stages else None,
        "yield_consistency_gap": bool(yield_consistency_gap), "process_stages": stage_results,
        "architecture": {
            "route": "steel_re_rolling", "design_status": "preliminary_screening",
            "process_sequence": stage_results, "equipment_schedule": equipment_schedule,
            "material_requirements": material_schedule,
            "annual_electricity_requirement_kwh": round(accepted * case.electricity_kwh_per_t_accepted, 2)
                                                   if case.electricity_kwh_per_t_accepted is not None else None,
            "utility_status": "user_input_incomplete" if case.electricity_kwh_per_t_accepted is None else "screened",
            "not_included": ["fuel quantity and GCV/NCV", "water and process utilities", "land and buildings",
                             "automation and IT stack", "installation and commissioning", "vendor compliance"]
        },
        "scheduled_hours_per_year": round(scheduled_hours, 2), "productive_hours_per_year": round(productive_hours, 2),
        "required_rate_t_per_hour": round(required_rate, 3), "bottleneck_equipment": bottleneck,
        "bottleneck_rate_t_per_hour": round(bottleneck_rate, 3),
        "capacity_t_per_year": round(annual_capacity, 2),
        "capacity_feasible": annual_capacity >= accepted,
        "capacity_headroom_t_per_year": round(annual_capacity - accepted, 2),
        "material_cost_per_year": round(material_cost, 2) if material_cost_complete else None,
        "electricity_cost_per_year": round(electricity_cost, 2) if electricity_cost_known else None,
        "annual_opex": round(annual_opex, 2) if annual_opex is not None else None,
        "monthly_opex": round(annual_opex / 12, 2) if annual_opex is not None else None,
        "cost_per_accepted_t": round(annual_opex / accepted, 2) if annual_opex is not None else None,
        "capex": round(capex, 2) if capex is not None else None,
        "working_capital_estimate": round(working_capital, 2) if working_capital is not None else None,
        "data_quality": {"materials": sorted({item.evidence for item in case.materials}),
                         "capex_complete": capex is not None, "operating_cost_complete": cost_inputs_complete,
                         "calculation_scope": "Screening estimate; excludes taxes, financing, land, buildings, installation, inventory changes and unentered costs."},
        "limitations": [
            "Steel re-rolling screening model; route-specific engineering review is required.",
            "Stage yields and equipment ratings are user-provided, not independently validated benchmarks.",
            "Stage capacity uses entered rated throughput, availability, scheduled hours and utilization; no product changeover or buffer model is included.",
            "BOM/yield differences are flagged; an unexplained difference is not silently reconciled.",
            "Missing material prices, tariffs, maintenance or other cost entries keep total operating cost and unit cost unavailable.",
        ],
    }


PROCESS_CATALOG = {
    "steel_re_rolling": {"name": "Steel re-rolling", "status": "stage_based_screening", "sequence_status": "illustrative_user_configurable",
        "stages": ["Incoming billet inspection", "Storage and handling", "Reheating", "Roughing", "Intermediate rolling", "Finishing rolling", "Cooling", "Cutting and bundling", "Quality inspection", "Finished goods storage", "Dispatch"],
        "input_schema": ["accepted_output_t_per_year", "process_stages", "materials", "equipment", "electricity_kwh_per_t_accepted", "electricity_price_per_kwh"]},
    "foundry": {"name": "Foundry", "status": "research_stage"},
    "forging": {"name": "Forging", "status": "research_stage"},
    "cement": {"name": "Cement manufacturing", "status": "research_stage"},
}
