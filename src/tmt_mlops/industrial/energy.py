from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class TariffSlab(BaseModel):
    upper_kwh: float | None = Field(default=None, gt=0)
    price_per_kwh: float = Field(ge=0)
    source_reference: str | None = Field(default=None, max_length=500)
    source_date: date | None = None
    geography: str | None = Field(default=None, max_length=160)


class MonthlyMeterReading(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    kwh: float = Field(ge=0)
    maximum_demand_kw: float | None = Field(default=None, ge=0)
    evidence_reference: str | None = Field(default=None, max_length=500)


class ElectricityConnection(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    contract_demand_kw: float | None = Field(default=None, ge=0)
    tariff_slabs: list[TariffSlab] = Field(default_factory=list, max_length=20)
    fixed_charge_per_month: float | None = Field(default=None, ge=0)
    demand_charge_per_kw: float | None = Field(default=None, ge=0)
    tax_fraction: float | None = Field(default=None, ge=0, le=1)
    power_factor_penalty_per_month: float | None = Field(default=None, ge=0)
    monthly_readings: list[MonthlyMeterReading] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_slabs(self):
        finite = [slab.upper_kwh for slab in self.tariff_slabs if slab.upper_kwh is not None]
        if finite != sorted(finite) or len(finite) != len(set(finite)):
            raise ValueError("Tariff slab upper limits must be strictly increasing")
        if self.tariff_slabs and self.tariff_slabs[-1].upper_kwh is not None:
            raise ValueError("The final tariff slab must have no upper_kwh limit")
        return self


class FuelRecord(BaseModel):
    fuel_type: Literal["coal", "png", "natural_gas", "furnace_oil", "diesel", "biomass", "lpg", "other"]
    name: str = Field(min_length=1, max_length=120)
    annual_consumption: float = Field(ge=0)
    purchase_unit: str = Field(min_length=1, max_length=40)
    delivered_price_per_unit: float | None = Field(default=None, ge=0)
    energy_content_mj_per_unit: float | None = Field(default=None, ge=0)
    conversion_efficiency: float | None = Field(default=None, gt=0, le=1)
    evidence_reference: str | None = Field(default=None, max_length=500)


class UtilityRecord(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    utility_type: Literal["water", "steam", "compressed_air", "cooling_water", "chilled_water", "industrial_gas", "wastewater", "etp", "other"]
    annual_quantity: float = Field(ge=0)
    unit: str = Field(min_length=1, max_length=40)
    price_per_unit: float | None = Field(default=None, ge=0)
    evidence_reference: str | None = Field(default=None, max_length=500)


class EnergyProfile(BaseModel):
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    electricity_connections: list[ElectricityConnection] = Field(default_factory=list, max_length=20)
    fuels: list[FuelRecord] = Field(default_factory=list, max_length=50)
    utilities: list[UtilityRecord] = Field(default_factory=list, max_length=100)


def _slab_charge(kwh: float, slabs: list[TariffSlab]) -> float | None:
    if not slabs:
        return None
    ordered = sorted(slabs, key=lambda item: item.upper_kwh if item.upper_kwh is not None else float("inf"))
    if ordered[-1].upper_kwh is not None:
        return None
    remaining = kwh
    lower = 0.0
    total = 0.0
    for slab in ordered:
        width = remaining if slab.upper_kwh is None else min(remaining, max(slab.upper_kwh - lower, 0))
        total += width * slab.price_per_kwh
        remaining -= width
        if slab.upper_kwh is not None:
            lower = slab.upper_kwh
        if remaining <= 0:
            break
    return total if remaining <= 0 else None


def calculate_energy_profile(profile: EnergyProfile) -> dict:
    electricity = []
    for connection in profile.electricity_connections:
        readings = connection.monthly_readings
        if len({item.month for item in readings}) != len(readings):
            raise ValueError(f"Duplicate month in meter readings for {connection.name}")
        annual_kwh = sum(item.kwh for item in readings)
        slab_costs = [_slab_charge(item.kwh, connection.tariff_slabs) for item in readings]
        tariff_complete = all(value is not None for value in slab_costs)
        demand_complete = (connection.demand_charge_per_kw is not None and
            (connection.demand_charge_per_kw == 0 or all(item.maximum_demand_kw is not None for item in readings)))
        fixed_complete = connection.fixed_charge_per_month is not None
        tax_complete = connection.tax_fraction is not None
        penalty_complete = connection.power_factor_penalty_per_month is not None
        cost_complete = tariff_complete and demand_complete and fixed_complete and tax_complete and penalty_complete
        subtotal = sum(value or 0 for value in slab_costs)
        if cost_complete:
            subtotal += connection.fixed_charge_per_month * len(readings)
            if connection.demand_charge_per_kw is not None:
                subtotal += sum(item.maximum_demand_kw or 0 for item in readings) * connection.demand_charge_per_kw
            subtotal += connection.power_factor_penalty_per_month * len(readings)
            subtotal *= 1 + connection.tax_fraction
        source_complete = all(item.evidence_reference for item in readings) and all(
            slab.source_reference and slab.source_date and slab.geography for slab in connection.tariff_slabs
        )
        electricity.append({"name": connection.name, "annual_kwh": round(annual_kwh, 3),
                            "annual_cost": round(subtotal, 2) if cost_complete else None,
                            "cost_complete": cost_complete,
                            "source_complete": source_complete,
                            "missing": [key for key, complete in (("tariff", tariff_complete),
                                ("demand charge/readings", demand_complete), ("fixed charge", fixed_complete),
                                ("tax treatment", tax_complete), ("power-factor penalty", penalty_complete)) if not complete]})

    fuels = []
    for item in profile.fuels:
        cost = item.annual_consumption * item.delivered_price_per_unit if item.delivered_price_per_unit is not None else None
        useful_energy = (item.annual_consumption * item.energy_content_mj_per_unit * item.conversion_efficiency
                         if item.energy_content_mj_per_unit is not None and item.conversion_efficiency is not None else None)
        fuels.append({"name": item.name, "fuel_type": item.fuel_type, "annual_consumption": item.annual_consumption,
                      "purchase_unit": item.purchase_unit, "annual_cost": round(cost, 2) if cost is not None else None,
                      "useful_energy_mj": round(useful_energy, 3) if useful_energy is not None else None,
                      "evidence_reference": item.evidence_reference,
                      "source_complete": bool(item.evidence_reference)})

    utilities = [{"name": item.name, "utility_type": item.utility_type, "annual_quantity": item.annual_quantity,
                  "unit": item.unit,
                  "annual_cost": round(item.annual_quantity * item.price_per_unit, 2) if item.price_per_unit is not None else None,
                  "evidence_reference": item.evidence_reference,
                  "source_complete": bool(item.evidence_reference)} for item in profile.utilities]
    all_costs = [item["annual_cost"] for item in electricity + fuels + utilities]
    return {
        "currency_code": profile.currency_code,
        "electricity": electricity,
        "fuels": fuels,
        "utilities": utilities,
        "annual_electricity_kwh": round(sum(item["annual_kwh"] for item in electricity), 3),
        "annual_energy_and_utility_cost": round(sum(value for value in all_costs if value is not None), 2)
            if all(value is not None for value in all_costs) else None,
        "cost_complete": bool(all_costs) and all(value is not None for value in all_costs),
        "source_complete": bool(electricity + fuels + utilities) and all(item["source_complete"] for item in electricity + fuels + utilities),
        "limitations": [
            "Electricity uses entered monthly meter readings and user-entered slab tariffs; no tariff is inferred.",
            "Entered prices can be calculated without evidence; source_complete remains false until bill, tariff, fuel and utility references are supplied.",
            "Fuel energy is reported only when calorific value and conversion efficiency are entered.",
            "Utility quantities and units are not converted across unlike utility types.",
            "Solar, storage dispatch, emissions and furnace heat balance are not modeled in this calculation.",
        ],
    }
