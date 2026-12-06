from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from tmt_mlops.db.models import Base


class FactoryProject(Base):
    __tablename__ = "factory_project"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(String(120), ForeignKey("organization.id", ondelete="RESTRICT"), index=True, default="local-workspace")
    name: Mapped[str] = mapped_column(String(160))
    mode: Mapped[str] = mapped_column(String(24))
    industry: Mapped[str] = mapped_column(String(120))
    route: Mapped[str] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(160), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="intake")
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    assumptions: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    calculation_version: Mapped[str] = mapped_column(String(80), default="")
    input_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    draft_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class FactoryCalculation(Base):
    __tablename__ = "factory_calculation"
    __table_args__ = (UniqueConstraint("project_id", "input_revision", name="uq_factory_calculation_project_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    input_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    calculation_version: Mapped[str] = mapped_column(String(80), nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryScenarioComparison(Base):
    __tablename__ = "factory_scenario_comparison"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    baseline_input_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryScenarioGeneration(Base):
    """Immutable result from one deterministic alternative-generation run."""
    __tablename__ = "factory_scenario_generation"
    __table_args__ = (UniqueConstraint("project_id", "generation_revision", name="uq_factory_scenario_generation_project_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    generation_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    baseline_input_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    energy_study_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryOperatingSystemGeneration(Base):
    """Immutable, encrypted operating-system package bound to its source revisions."""
    __tablename__ = "factory_operating_system_generation"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "generation_revision",
            name="uq_factory_os_generation_project_revision",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    generation_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_draft_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_input_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    source_energy_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_lifecycle_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_blob: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryDraftRevision(Base):
    __tablename__ = "factory_draft_revision"
    __table_args__ = (UniqueConstraint("project_id", "draft_revision", name="uq_factory_draft_project_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(40), nullable=False)
    draft_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OrganizationEquipment(Base):
    __tablename__ = "organization_equipment"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id: Mapped[str] = mapped_column(ForeignKey("organization.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    record: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryEnergyStudy(Base):
    __tablename__ = "factory_energy_study"
    __table_args__ = (UniqueConstraint("project_id", "study_revision", name="uq_factory_energy_project_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    study_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryLifecycleStudy(Base):
    __tablename__ = "factory_lifecycle_study"
    __table_args__ = (UniqueConstraint("project_id", "study_revision", name="uq_factory_lifecycle_project_revision"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    study_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    input_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    result_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryDocument(Base):
    __tablename__ = "factory_document"
    __table_args__ = (UniqueConstraint("project_id", "sha256", name="uq_factory_document_project_sha256"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey("organization.id", ondelete="CASCADE"), index=True)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(240), nullable=False)
    scan_status: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_started")
    uploaded_by: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FactoryDocumentCandidate(Base):
    __tablename__ = "factory_document_candidate"
    __table_args__ = (UniqueConstraint("document_id", "candidate_index", name="uq_document_candidate_index"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(ForeignKey("factory_document.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("factory_project.id", ondelete="CASCADE"), index=True)
    candidate_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_location: Mapped[str] = mapped_column(String(240), nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewer_note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
