from __future__ import annotations

from math import isclose
from typing import Literal

from datetime import date

from pydantic import BaseModel, Field, model_validator

from tmt_mlops.industrial.steel_rolling import RollingCase, calculate_rolling


class ScenarioInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    case: RollingCase
    initial_investment: float | None = Field(default=None, ge=0)
    investment_evidence: Literal["invoice", "vendor_quote", "estimate", "assumption"] | None = None


class ProjectScenarioRequest(BaseModel):
    alternatives: list[ScenarioInput] = Field(min_length=1, max_length=8)
    baseline_initial_investment: float | None = Field(default=None, ge=0)
    baseline_investment_evidence: Literal["invoice", "vendor_quote", "estimate", "assumption"] | None = None
    horizon_years: int = Field(ge=1, le=30)
    discount_rate: float | None = Field(default=None, ge=0, le=1)
    quality_equivalence_source: str | None = Field(default=None, min_length=1, max_length=500)
    quality_equivalence_reviewer: str | None = Field(default=None, min_length=1, max_length=254)
    quality_equivalence_date: date | None = None

    @model_validator(mode="after")
    def validate_quality_review(self):
        supplied = (self.quality_equivalence_source, self.quality_equivalence_reviewer,
                    self.quality_equivalence_date)
        if any(supplied) and not all(supplied):
            raise ValueError("Quality equivalence requires a source, reviewer and date")
        return self


class ScenarioComparisonRequest(BaseModel):
    baseline: ScenarioInput
    alternatives: list[ScenarioInput] = Field(min_length=1, max_length=8)
    horizon_years: int = Field(ge=1, le=30)
    discount_rate: float | None = Field(default=None, ge=0, le=1)


def compare_scenarios(request: ScenarioComparisonRequest) -> dict:
    baseline_calc = calculate_rolling(request.baseline.case)
    baseline = {"name": request.baseline.name, "case": request.baseline,
                "calculation": baseline_calc}
    candidates = [baseline] + [
        {"name": item.name, "case": item, "calculation": calculate_rolling(item.case)}
        for item in request.alternatives
    ]
    results = []
    for item in candidates:
        case = item["case"]
        calc = item["calculation"]
        same_currency = case.case.currency_code == request.baseline.case.currency_code
        same_output = isclose(case.case.accepted_output_t_per_year,
                              request.baseline.case.accepted_output_t_per_year,
                              rel_tol=0, abs_tol=0.005)
        feasible = bool(calc["capacity_feasible"] and baseline_calc["capacity_feasible"])
        comparable = same_currency and same_output and feasible
        reasons = []
        if not same_currency:
            reasons.append("Reporting currencies differ")
        if not same_output:
            reasons.append("Accepted output differs; scenarios are not normalized")
        if not feasible:
            reasons.append("One or both configurations do not meet the accepted-output target")

        baseline_opex = baseline_calc["annual_opex"]
        scenario_opex = calc["annual_opex"]
        costs_complete = baseline_opex is not None and scenario_opex is not None
        annual_savings = baseline_opex - scenario_opex if costs_complete and comparable else None
        baseline_investment = request.baseline.initial_investment
        scenario_investment = case.initial_investment
        investment_complete = baseline_investment is not None and scenario_investment is not None
        incremental_investment = scenario_investment - baseline_investment if investment_complete else None
        payback = None
        npv = None
        if comparable and annual_savings is not None and investment_complete and annual_savings > 0:
            payback = max(0.0, incremental_investment) / annual_savings
            if request.discount_rate is not None:
                rate = request.discount_rate
                annuity_factor = request.horizon_years if rate == 0 else (1 - (1 + rate) ** -request.horizon_years) / rate
                npv = -incremental_investment + annual_savings * annuity_factor
        elif comparable and annual_savings is not None and investment_complete and request.discount_rate is not None:
            rate = request.discount_rate
            annuity_factor = request.horizon_years if rate == 0 else (1 - (1 + rate) ** -request.horizon_years) / rate
            npv = -incremental_investment + annual_savings * annuity_factor

        tco = (case.initial_investment + calc["annual_opex"] * request.horizon_years
               if case.initial_investment is not None and calc["annual_opex"] is not None else None)
        if not comparable:
            recommendation = "Not comparable under the entered production, currency and capacity constraints."
        elif annual_savings is None:
            recommendation = "Incomplete cost inputs; operating savings and unit-cost comparison are unavailable."
        elif annual_savings <= 0:
            recommendation = "The entered configuration does not reduce annual operating cost; no savings are claimed."
        elif not investment_complete:
            recommendation = "Lower entered annual operating cost, but lifecycle metrics are unavailable until both investments are entered."
        elif npv is not None and npv <= 0:
            recommendation = "The proposed investment is not justified by the entered cost boundary and assumptions."
        elif npv is not None:
            recommendation = "Positive NPV within the entered cost boundary; engineering validation is still required."
        else:
            recommendation = "Annual operating cost is lower; enter a discount rate to calculate NPV."
        results.append({
            "name": item["name"], "is_baseline": item is baseline,
            "comparable": comparable, "comparison_reasons": reasons,
            "accepted_output_t_per_year": calc["accepted_output_t_per_year"],
            "capacity_t_per_year": calc["capacity_t_per_year"],
            "capacity_feasible": calc["capacity_feasible"],
            "annual_opex": calc["annual_opex"], "cost_per_accepted_t": calc["cost_per_accepted_t"],
            "initial_investment": case.initial_investment,
            "investment_evidence": case.investment_evidence,
            "annual_savings_vs_baseline": annual_savings,
            "incremental_investment_vs_baseline": incremental_investment,
            "simple_payback_years": payback, "npv_vs_baseline": npv,
            "horizon_years": request.horizon_years, "screened_tco": tco,
            "calculation": calc, "recommendation": recommendation,
        })
    return {
        "comparison_status": "complete" if all(item["comparable"] for item in results) else "partially_comparable",
        "currency_code": request.baseline.case.currency_code,
        "horizon_years": request.horizon_years, "discount_rate": request.discount_rate,
        "financial_boundary": "Entered direct operating cost plus entered initial investment; excludes tax, financing schedules, inflation, replacements, salvage, and costs left blank.",
        "scenarios": results,
        "limitations": [
            "Scenarios are user-entered configurations; the system does not auto-select or invent equipment changes.",
            "TCO is a simple undiscounted screening sum; NPV uses a constant annual savings annuity and user-entered discount rate.",
            "Payback, NPV and TCO are withheld when the required cost or investment input is missing.",
            "All results are preliminary and require process and financial review.",
        ],
    }


def compare_project_scenarios(baseline_case: RollingCase, request: ProjectScenarioRequest) -> dict:
    baseline = ScenarioInput(name="Saved project baseline", case=baseline_case,
                             initial_investment=request.baseline_initial_investment,
                             investment_evidence=request.baseline_investment_evidence)
    comparison = ScenarioComparisonRequest(
        baseline=baseline, alternatives=request.alternatives,
        horizon_years=request.horizon_years, discount_rate=request.discount_rate
    )
    result = compare_scenarios(comparison)
    quality_verified = bool(request.quality_equivalence_source and request.quality_equivalence_reviewer and
                            request.quality_equivalence_date)
    result["quality_equivalence_validated"] = quality_verified
    result["quality_equivalence_source"] = request.quality_equivalence_source
    result["quality_equivalence_reviewer"] = request.quality_equivalence_reviewer
    result["quality_equivalence_date"] = request.quality_equivalence_date.isoformat() if request.quality_equivalence_date else None
    if not quality_verified:
        for scenario in result["scenarios"][1:]:
            scenario["comparable"] = False
            scenario["comparison_reasons"].append("Product-grade quality equivalence has no reviewed evidence.")
            scenario["annual_savings_vs_baseline"] = None
            scenario["simple_payback_years"] = None
            scenario["npv_vs_baseline"] = None
            scenario["recommendation"] = "Quality equivalence must be reviewed before financial comparison or savings claims."
        result["comparison_status"] = "partially_comparable"
        result["limitations"].append("Product-grade quality equivalence is not reviewed; savings and lifecycle comparison are withheld.")
    return result
