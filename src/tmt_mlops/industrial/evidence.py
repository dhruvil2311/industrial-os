from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class EvidenceValue(BaseModel):
    field_path: str = Field(min_length=1, max_length=240)
    value: Any = None
    unit: str | None = Field(default=None, max_length=80)
    source_type: Literal[
        "customer_actual", "vendor_quote", "technical_datasheet", "meter_reading",
        "public_reference", "engineering_assumption", "model_estimate", "unknown",
    ]
    state: Literal["entered", "extracted_pending_review", "verified", "rejected", "assumption", "source_removed"]
    source_reference: str | None = Field(default=None, max_length=500)
    source_date: date | None = None
    observed_at: datetime | None = None
    reviewer: str | None = Field(default=None, max_length=254)
    confidence: float | None = Field(default=None, ge=0, le=1)
    low_value: float | None = None
    high_value: float | None = None

    @model_validator(mode="after")
    def validate_review_and_range(self):
        if self.state == "verified" and (not self.reviewer or not self.source_reference):
            raise ValueError("Verified values require a reviewer and source reference")
        if self.low_value is not None and self.high_value is not None and self.low_value > self.high_value:
            raise ValueError("low_value cannot exceed high_value")
        if self.state == "extracted_pending_review" and self.source_type != "unknown" and not self.source_reference:
            raise ValueError("Extracted values require a source reference")
        return self


class ProjectDraftRequest(BaseModel):
    schema_version: str = Field(default="project-draft-1.0", min_length=1, max_length=40)
    profile: dict[str, Any] = Field(default_factory=dict)
    evidence: list[EvidenceValue] = Field(default_factory=list, max_length=2000)


class ProjectDraftResponse(ProjectDraftRequest):
    project_id: str
    draft_revision: int
    created_at: datetime | None = None
