from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


CAPEX_CATEGORIES = {
    "land", "building", "civil", "machinery", "installation", "epc", "commissioning",
    "training", "financing_fees", "taxes", "other_capex",
}
OPEX_CATEGORIES = {
    "raw_materials", "electricity", "fuels", "labor", "maintenance", "consumables",
    "waste_byproducts", "freight", "water_effluent", "software", "insurance", "other_opex",
}
ALL_CATEGORIES = CAPEX_CATEGORIES | OPEX_CATEGORIES
CostCategory = Literal[
    "land", "building", "civil", "machinery", "installation", "epc", "commissioning",
    "training", "financing_fees", "taxes", "other_capex",
    "raw_materials", "electricity", "fuels", "labor", "maintenance", "consumables",
    "waste_byproducts", "freight", "water_effluent", "software", "insurance", "other_opex",
]


class CostLine(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    category: CostCategory
    amount: float = Field(ge=0)
    low_amount: float | None = Field(default=None, ge=0)
    high_amount: float | None = Field(default=None, ge=0)
    evidence_class: Literal["actual", "quote", "reference", "estimate", "assumption"]
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    price_date: date | None = None
    source_reference: str | None = Field(default=None, max_length=500)
    tax_treatment: Literal["included", "excluded", "unknown"] = "unknown"
    escalation_fraction: float | None = Field(default=None, ge=-0.5, le=1)
    @model_validator(mode="after")
    def validate_line(self):
        if not self.source_reference:
            raise ValueError("Every cost line requires a source reference or an explicit assumption note")
        if self.evidence_class != "assumption" and not self.price_date:
            raise ValueError("Actual, quote, reference and estimate costs require a price date")
        if self.low_amount is not None and self.high_amount is not None and self.low_amount > self.high_amount:
            raise ValueError("low_amount cannot exceed high_amount")
        return self


class LifecycleStudyRequest(BaseModel):
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    base_year: int = Field(ge=2000, le=2200)
    horizon_years: int = Field(ge=1, le=30)
    discount_rate: float | None = Field(default=None, ge=0, le=1)
    cost_lines: list[CostLine] = Field(default_factory=list, max_length=500)
    complete_categories: list[CostCategory] = Field(default_factory=list, max_length=24)
    unchanged_cost_categories: list[CostCategory] = Field(default_factory=list, max_length=24)
    annual_production_t: list[float] = Field(default_factory=list, max_length=30)
    selling_price_per_t: float | None = Field(default=None, ge=0)
    selling_price_source: str | None = Field(default=None, max_length=500)
    selling_price_date: date | None = None
    selling_price_escalation: float | None = Field(default=None, ge=-0.5, le=1)
    salvage_value: float | None = Field(default=None, ge=0)
    salvage_source: str | None = Field(default=None, max_length=500)
    receivables_amount: float | None = Field(default=None, ge=0)
    inventory_days: float | None = Field(default=None, ge=0, le=365)
    payables_days: float | None = Field(default=None, ge=0, le=365)
    tax_rate: float | None = Field(default=None, ge=0, le=1)
    financing_cash_flows: list[float] = Field(default_factory=list, max_length=30)
    replacement_expenditure: list[float] = Field(default_factory=list, max_length=30)
    sensitivity: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_scope(self):
        if any(line.currency_code != self.currency_code for line in self.cost_lines):
            raise ValueError("All cost lines must use the study reporting currency; exchange rates are not inferred")
        if self.annual_production_t and len(self.annual_production_t) != self.horizon_years:
            raise ValueError("Annual production must contain one user-entered value per study year")
        if self.selling_price_per_t is not None and (not self.selling_price_source or not self.selling_price_date):
            raise ValueError("Revenue price requires source and price date")
        if self.salvage_value not in (None, 0) and not self.salvage_source:
            raise ValueError("Non-zero salvage value requires a source reference")
        if any(value < 0 for value in self.annual_production_t):
            raise ValueError("Annual production cannot be negative")
        if self.financing_cash_flows and len(self.financing_cash_flows) != self.horizon_years:
            raise ValueError("financing_cash_flows must contain one value per study year")
        if self.replacement_expenditure and len(self.replacement_expenditure) != self.horizon_years:
            raise ValueError("replacement_expenditure must contain one value per study year")
        if len(set(self.complete_categories)) != len(self.complete_categories):
            raise ValueError("complete_categories cannot contain duplicates")
        if len(set(self.unchanged_cost_categories)) != len(self.unchanged_cost_categories):
            raise ValueError("unchanged_cost_categories cannot contain duplicates")
        return self


def _irr(cash_flows: list[float]) -> float | None:
    if not any(value < 0 for value in cash_flows) or not any(value > 0 for value in cash_flows):
        return None
    signs = [value > 0 for value in cash_flows if value != 0]
    if sum(left != right for left, right in zip(signs, signs[1:])) != 1:
        return None
    low, high = -0.9999, 10.0
    def npv(rate: float) -> float:
        return sum(value / ((1 + rate) ** year) for year, value in enumerate(cash_flows))
    if npv(low) * npv(high) > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        value = npv(mid)
        if abs(value) < 1e-7:
            return mid
        if npv(low) * value <= 0:
            high = mid
        else:
            low = mid
    return (low + high) / 2


def calculate_lifecycle(request: LifecycleStudyRequest) -> dict:
    if len({line.currency_code for line in request.cost_lines}) > 1:
        raise ValueError("Mixed currencies cannot be summed")
    tax_treatment_complete = all(line.tax_treatment != "unknown" for line in request.cost_lines)
    capex_known = tax_treatment_complete and all(category in request.complete_categories for category in CAPEX_CATEGORIES)
    opex_known = tax_treatment_complete and all(category in request.complete_categories for category in OPEX_CATEGORIES)
    capex = sum(line.amount for line in request.cost_lines if line.category in CAPEX_CATEGORIES)
    opex_by_category = {category: sum(line.amount for line in request.cost_lines if line.category == category)
                        for category in OPEX_CATEGORIES}
    annual_opex = sum(opex_by_category.values())
    working_capital = None
    if opex_known:
        material_cost = opex_by_category["raw_materials"]
        inventory = material_cost * (request.inventory_days or 0) / 365 if request.inventory_days is not None else None
        payable = material_cost * (request.payables_days or 0) / 365 if request.payables_days is not None else None
        if inventory is not None and payable is not None and request.receivables_amount is not None:
            working_capital = max(0.0, inventory + request.receivables_amount - payable)

    complete = capex_known and opex_known and working_capital is not None
    escalation_known = all(
        line.escalation_fraction is not None or line.category in request.unchanged_cost_categories
        for line in request.cost_lines if line.category in OPEX_CATEGORIES
    )
    cash_flows: list[float] = []
    annual_costs: list[float] = []
    unit_costs: list[float | None] = []
    economic_cash_flows_complete = (
        complete and escalation_known and request.selling_price_per_t is not None
        and request.selling_price_escalation is not None
        and len(request.annual_production_t) == request.horizon_years
    )
    tco = None
    if complete and escalation_known:
        cash_flows.append(-(capex + (working_capital or 0)))
        for year in range(request.horizon_years):
            cost = sum(line.amount * (1 + (line.escalation_fraction or 0)) ** year
                       for line in request.cost_lines if line.category in OPEX_CATEGORIES)
            annual_costs.append(cost)
            production = request.annual_production_t[year] if request.annual_production_t else None
            unit_costs.append(cost / production if production and production > 0 else None)
            revenue = (production * request.selling_price_per_t *
                       (1 + (request.selling_price_escalation or 0)) ** year
                       if production is not None and request.selling_price_per_t is not None else 0.0)
            replacement = (request.replacement_expenditure[year]
                           if request.replacement_expenditure else 0.0)
            financing = (request.financing_cash_flows[year]
                         if request.financing_cash_flows else 0.0)
            tax = max(0.0, revenue - cost) * request.tax_rate if request.tax_rate is not None else 0.0
            working_capital_release = (working_capital or 0) if year == request.horizon_years - 1 else 0
            cash_flows.append(revenue - cost - replacement + financing - tax + working_capital_release)
        cash_flows[-1] += request.salvage_value or 0
        tco = round(capex + sum(annual_costs) + working_capital - (request.salvage_value or 0), 2)
    npv = (sum(value / ((1 + request.discount_rate) ** year)
               for year, value in enumerate(cash_flows))
           if economic_cash_flows_complete and request.discount_rate is not None else None)
    irr = _irr(cash_flows) if economic_cash_flows_complete else None
    payback = None
    if economic_cash_flows_complete:
        cumulative = cash_flows[0]
        if cumulative >= 0:
            payback = 0.0
        for year, value in enumerate(cash_flows[1:], 1):
            if payback is not None:
                break
            previous = cumulative
            cumulative += value
            if cumulative >= 0 and value > 0:
                payback = year - 1 + (-previous / value)
                break
    sensitivity = {}
    for name, factor in request.sensitivity.items():
        sensitivity[name] = round(factor, 6)
    sensitivity["cost_and_revenue_factors_applied"] = False
    break_even_tonnes = None
    if opex_known and request.selling_price_per_t and annual_costs:
        break_even_tonnes = round(annual_costs[0] / request.selling_price_per_t, 3)
    return {
        "currency_code": request.currency_code,
        "capex": round(capex, 2) if capex_known else None,
        "annual_opex": round(annual_opex, 2) if opex_known else None,
        "monthly_opex": round(annual_opex / 12, 2) if opex_known else None,
        "cost_scope_complete": complete,
        "cash_flow_scope_complete": economic_cash_flows_complete,
        "escalation_inputs_complete": escalation_known,
        "tax_treatment_complete": tax_treatment_complete,
        "missing_capex_categories": sorted(CAPEX_CATEGORIES - set(request.complete_categories)),
        "missing_opex_categories": sorted(OPEX_CATEGORIES - set(request.complete_categories)),
        "working_capital": round(working_capital, 2) if working_capital is not None else None,
        "annual_costs": [round(value, 2) for value in annual_costs],
        "unit_cost_by_year": [round(value, 4) if value is not None else None for value in unit_costs],
        "cash_flows": [round(value, 2) for value in cash_flows],
        "npv_pre_tax_unlevered": round(npv, 2) if npv is not None else None,
        "irr_pre_tax_unlevered": round(irr, 6) if irr is not None else None,
        "simple_payback_years": round(payback, 3) if payback is not None else None,
        "tco": tco,
        "tco_5_year": round(capex + sum(annual_costs[:5]) + working_capital -
                             ((request.salvage_value or 0) if request.horizon_years <= 5 else 0), 2)
                     if complete and escalation_known and request.horizon_years >= 5 else None,
        "tco_10_year": round(capex + sum(annual_costs[:10]) + working_capital -
                              ((request.salvage_value or 0) if request.horizon_years <= 10 else 0), 2)
                      if complete and escalation_known and request.horizon_years >= 10 else None,
        "break_even_output_t_per_year": break_even_tonnes,
        "sensitivity_factors": sensitivity,
        "tax_rate": request.tax_rate,
        "replacement_expenditure": request.replacement_expenditure,
        "financing_cash_flows": request.financing_cash_flows,
        "limitations": [
            "Completeness is the user's declaration by cost category; currency conversion is not performed.",
            "Cash flows are pre-tax and unlevered; financing schedules, income tax, inflation and replacement schedules are not modeled.",
            "Revenue metrics require user-supplied annual production and sourced selling price; no price or output is inferred.",
            "A positive or negative result is a screening calculation and is not an investment recommendation.",
        ],
    }
