from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class EquipmentCatalogInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    category: str = Field(min_length=1, max_length=100)
    applicable_routes: list[str] = Field(default_factory=list, max_length=50)
    applicable_stages: list[str] = Field(default_factory=list, max_length=100)
    manufacturer: str | None = Field(default=None, max_length=160)
    vendor: str | None = Field(default=None, max_length=160)
    model: str | None = Field(default=None, max_length=160)
    rated_capacity: float | None = Field(default=None, gt=0)
    capacity_unit: str | None = Field(default=None, max_length=40)
    availability_fraction: float | None = Field(default=None, gt=0, le=1)
    minimum_capacity: float | None = Field(default=None, gt=0)
    maximum_capacity: float | None = Field(default=None, gt=0)
    connected_kw: float | None = Field(default=None, ge=0)
    fuel_requirements: dict[str, Any] = Field(default_factory=dict)
    utility_requirements: dict[str, Any] = Field(default_factory=dict)
    efficiency: dict[str, Any] = Field(default_factory=dict)
    physical_requirements: dict[str, Any] = Field(default_factory=dict)
    installation_requirements: dict[str, Any] = Field(default_factory=dict)
    useful_life_years: float | None = Field(default=None, gt=0)
    maintenance_requirements: dict[str, Any] = Field(default_factory=dict)
    automation_compatibility: dict[str, Any] = Field(default_factory=dict)
    utility_scope_confirmed: bool = False
    physical_requirements_reviewed: bool = False
    purchase_price: float | None = Field(default=None, ge=0)
    installation_cost: float | None = Field(default=None, ge=0)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    price_date: date | None = None
    price_source: str | None = Field(default=None, max_length=500)
    technical_source: str | None = Field(default=None, max_length=500)
    validation_reviewer: str | None = Field(default=None, max_length=254)
    quote_status: Literal["quotation_required", "indicative", "quoted", "purchased"] = "quotation_required"
    validation_status: Literal["unverified", "customer_confirmed", "engineer_reviewed", "rejected"] = "unverified"
    is_active: bool = True

    @model_validator(mode="after")
    def validate_units_sources(self):
        if self.rated_capacity is not None and not self.capacity_unit:
            raise ValueError("Rated capacity requires a unit")
        if self.minimum_capacity is not None and self.maximum_capacity is not None and self.minimum_capacity > self.maximum_capacity:
            raise ValueError("Minimum capacity cannot exceed maximum capacity")
        if self.purchase_price is not None or self.installation_cost is not None:
            if not self.currency_code or not self.price_date or not self.price_source:
                raise ValueError("Entered prices require currency, price date and source")
        if self.validation_status == "engineer_reviewed" and (not self.technical_source or not self.validation_reviewer):
            raise ValueError("Engineer-reviewed equipment requires a technical source and reviewer")
        if self.validation_status == "engineer_reviewed" and (
            not self.utility_scope_confirmed or not self.physical_requirements_reviewed
        ):
            raise ValueError("Engineer-reviewed equipment requires reviewed utility and physical requirements")
        return self
