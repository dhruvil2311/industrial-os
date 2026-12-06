from __future__ import annotations

import hashlib
import io
import logging
import os
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, Response
import pandas as pd
from pydantic import BaseModel, Field, ValidationError, model_validator
from urllib.parse import quote
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from tmt_mlops.db.session import get_session_factory, init_db
from tmt_mlops.industrial import models as _industrial_models  # noqa: F401
from tmt_mlops.industrial.models import FactoryCalculation, FactoryDocument, FactoryDocumentCandidate, FactoryDraftRevision, FactoryEnergyStudy, FactoryLifecycleStudy, FactoryOperatingSystemGeneration, FactoryProject, FactoryScenarioComparison, FactoryScenarioGeneration, OrganizationEquipment
from tmt_mlops.industrial.identity import (
    LoginRequest, Organization, RegisterRequest, RevokedAccessToken, User, create_access_token,
    current_user, decode_access_token, hash_password, login_is_limited, login_throttle_keys,
    generate_mfa_secret, hash_recovery_code, record_login_failure, require_role,
    reset_login_failures, verify_password, verify_totp,
)
from tmt_mlops.industrial.identity import OrganizationInvitation, PasswordRecoveryToken
from tmt_mlops.industrial.economics import ProjectScenarioRequest, ScenarioInput, compare_project_scenarios
from tmt_mlops.industrial.scenario_engine import ScenarioGenerationRequest, generate_alternatives
from tmt_mlops.industrial.evidence import EvidenceValue, ProjectDraftRequest
from tmt_mlops.industrial.equipment import EquipmentCatalogInput
from tmt_mlops.industrial.energy import EnergyProfile, calculate_energy_profile
from tmt_mlops.industrial.it_ot import ITOTArchitectureRequest, generate_it_ot_architecture
from tmt_mlops.industrial.operating_system import (
    OperatingSystemDiscoveryRequest, build_as_is_architecture, build_target_operating_system,
)
from tmt_mlops.industrial.operating_system_package import (
    build_cost_scope, build_operating_system_bundle, build_synthetic_demo_bundle,
    build_synthetic_demo_operating_system_preview, package_filename,
)
from tmt_mlops.industrial.lifecycle import LifecycleStudyRequest, calculate_lifecycle
from tmt_mlops.industrial.documents import (
    MAX_DOCUMENT_BYTES, decrypt_document, delete_document, encrypt_document, extract_document, load_document,
    ping_clamav, scan_with_clamav, store_document, validate_document,
    validate_encryption_key,
)
from tmt_mlops.industrial.exports import build_pdf, build_workbook
from tmt_mlops.industrial.steel_rolling import PROCESS_CATALOG, ProjectCreate, RollingCase, calculate_rolling
from tmt_mlops.model.validation import REQUIRED_COLUMNS, evaluate_prediction_evidence
from tmt_mlops.services.audit import record_event
from tmt_mlops.utils.logging import configure_logging

configure_logging()
logger = logging.getLogger(__name__)
MAX_VALIDATION_ROWS = 100_000
MAX_OPERATING_SYSTEM_PACKAGE_BYTES = 20 * 1024 * 1024


def demo_preview_enabled() -> bool:
    return os.getenv("INDUSTRIAL_OS_DEMO_PREVIEW", "").strip().lower() in {"1", "true", "yes"}


class GeneratedScenarioComparisonRequest(BaseModel):
    candidate_id: str
    horizon_years: int = Field(ge=1, le=30)
    discount_rate: float | None = Field(default=None, ge=0, le=1)
    baseline_initial_investment: float | None = Field(default=None, ge=0)
    baseline_investment_evidence: Literal["invoice", "vendor_quote", "estimate", "assumption"] | None = None
    candidate_initial_investment: float | None = Field(default=None, ge=0)
    candidate_investment_evidence: Literal["invoice", "vendor_quote", "estimate", "assumption"] | None = None
    quality_equivalence_source: str | None = Field(default=None, min_length=1, max_length=500)
    quality_equivalence_reviewer: str | None = Field(default=None, min_length=1, max_length=254)
    quality_equivalence_date: date | None = None

    @model_validator(mode="after")
    def validate_review(self):
        supplied = (self.quality_equivalence_source, self.quality_equivalence_reviewer,
                    self.quality_equivalence_date)
        if any(supplied) and not all(supplied):
            raise ValueError("Quality equivalence requires a source, reviewer and date")
        return self


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    record_event("service_started", "Industrial OS Designer API started", metadata={"version": "0.3.0"})
    yield
    record_event("service_stopped", "Industrial OS Designer API stopped")


app = FastAPI(
    title="Industrial OS Designer",
    version="0.3.0",
    description="Project-centric factory architecture and techno-economic screening. Calculations are deterministic and assumptions are explicit.",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","), allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"], allow_headers=["*"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    logger.info("request_id=%s method=%s path=%s latency_ms=%.2f", request_id, request.method, request.url.path, (time.perf_counter() - started) * 1000)
    return response


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def workspace():
    html_path = Path(__file__).resolve().parents[3] / "web" / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/health/live", tags=["health"])
def liveness():
    return {"status": "alive", "timestamp": datetime.now(UTC).isoformat()}


@app.get("/health/ready", tags=["health"])
def readiness():
    try:
        with get_session_factory()() as session:
            session.execute(select(1))
        if os.getenv("APP_ENV", "development").lower() in {"production", "prod"}:
            validate_encryption_key()
            if not demo_preview_enabled():
                storage_path = Path(os.getenv("DOCUMENT_STORAGE_DIR", "data/documents")).resolve()
                if not storage_path.is_dir() or not os.path.ismount(storage_path):
                    raise RuntimeError("Persistent document storage is not mounted")
                ping_clamav()
        response = {"status": "ready", "service": "industrial-os-designer", "engineering_route": "steel_re_rolling"}
        if demo_preview_enabled():
            response["deployment_mode"] = "demo_preview"
        return response
    except Exception as exc:
        raise HTTPException(status_code=503, detail="A required service dependency is unavailable") from exc


@app.get("/api/v1/processes", tags=["engineering"])
def processes():
    return {"processes": list(PROCESS_CATALOG.values())}


def set_session_cookies(response: Response, token: str) -> None:
    secure = os.getenv("APP_ENV", "development").lower() in {"production", "prod"}
    response.set_cookie("industrial_access", token, max_age=3600, httponly=True,
                        secure=secure, samesite="strict", path="/")
    response.set_cookie("industrial_csrf", secrets.token_urlsafe(32), max_age=3600,
                        httponly=False, secure=secure, samesite="strict", path="/")


@app.post("/api/v1/auth/register", tags=["identity"])
def register(request: RegisterRequest, response: Response):
    enabled_default = "false" if os.getenv("APP_ENV", "development").lower() in {"production", "prod"} else "true"
    if demo_preview_enabled() or os.getenv("ALLOW_ORGANIZATION_REGISTRATION", enabled_default).strip().lower() not in {"1", "true", "yes"}:
        raise HTTPException(status_code=403, detail="Organization self-registration is disabled")
    email = request.email.strip().lower()
    with get_session_factory().begin() as session:
        if session.query(User).filter_by(email=email).first():
            raise HTTPException(status_code=409, detail="Email is already registered")
        organization = Organization(id=str(uuid.uuid4()), name=request.organization_name.strip())
        user = User(id=str(uuid.uuid4()), email=email, password_hash=hash_password(request.password),
                    organization_id=organization.id, role="admin")
        session.add_all([organization, user])
        session.flush()
        token = create_access_token(user)
        set_session_cookies(response, token)
        return {"access_token": token, "token_type": "bearer",
                "user": {"id": user.id, "email": user.email, "role": user.role},
                "organization": {"id": organization.id, "name": organization.name}}


@app.post("/api/v1/auth/login", tags=["identity"])
def login(request: LoginRequest, response: Response, http_request: Request):
    email = request.email.strip().lower()
    remote_address = http_request.client.host if http_request.client else "unknown"
    throttle_keys = login_throttle_keys(email, remote_address)
    if login_is_limited(throttle_keys):
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again in 15 minutes.",
                            headers={"Retry-After": "900"})
    with get_session_factory()() as session:
        user = session.query(User).filter_by(email=email).first()
        valid_password = user is not None and verify_password(request.password, user.password_hash)
        active = bool(user and user.is_active)
        if valid_password and active:
            if user.mfa_enabled:
                recovery_match = bool(
                    request.mfa_code and user.recovery_codes_hash and
                    hash_recovery_code(request.mfa_code) in user.recovery_codes_hash
                )
                totp_valid = bool(
                    request.mfa_code and user.mfa_secret_hash and
                    verify_totp(user.mfa_secret_hash, request.mfa_code)
                )
                if not (totp_valid or recovery_match):
                    record_login_failure(throttle_keys[0], failure_limit=5)
                    record_login_failure(throttle_keys[1], failure_limit=30)
                    raise HTTPException(status_code=401, detail="Valid MFA code is required")
                if recovery_match:
                    user.recovery_codes_hash = [
                        value for value in (user.recovery_codes_hash or [])
                        if value != hash_recovery_code(request.mfa_code)
                    ]
                    session.commit()
            token = create_access_token(user)
            user_data = {"id": user.id, "email": user.email, "role": user.role}
            organization_id = user.organization_id
    if not valid_password or not active:
        record_login_failure(throttle_keys[0], failure_limit=5)
        record_login_failure(throttle_keys[1], failure_limit=30)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    reset_login_failures(throttle_keys[0])
    set_session_cookies(response, token)
    return {"access_token": token, "token_type": "bearer", "user": user_data,
            "organization": {"id": organization_id}}


@app.post("/api/v1/auth/logout", tags=["identity"])
def logout(request: Request, response: Response, user: User = Depends(current_user)):
    authorization = request.headers.get("Authorization", "")
    token = authorization[7:] if authorization.lower().startswith("bearer ") else request.cookies.get("industrial_access", "")
    claims = decode_access_token(token)
    with get_session_factory().begin() as session:
        session.query(RevokedAccessToken).filter(RevokedAccessToken.expires_at <= time.time()).delete()
        session.merge(RevokedAccessToken(token_digest=hashlib.sha256(token.encode()).hexdigest(),
                                         expires_at=float(claims["exp"]), revoked_at=time.time()))
    response.delete_cookie("industrial_access", path="/")
    response.delete_cookie("industrial_csrf", path="/")
    record_event("user_signed_out", "User access token revoked", metadata={
        "organization_id": user.organization_id, "user_id": user.id,
    })
    return {"status": "signed_out", "user_id": user.id}


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@app.post("/api/v1/auth/password/change", tags=["identity"])
def change_password(request: PasswordChangeRequest, response: Response,
                    user: User = Depends(current_user)):
    with get_session_factory().begin() as session:
        account = session.get(User, user.id)
        if account is None or not verify_password(request.current_password, account.password_hash):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        if verify_password(request.new_password, account.password_hash):
            raise HTTPException(status_code=422, detail="New password must differ from the current password")
        account.password_hash = hash_password(request.new_password)
        account.token_version += 1
    response.delete_cookie("industrial_access", path="/")
    response.delete_cookie("industrial_csrf", path="/")
    record_event("user_password_changed", "User password changed and existing sessions invalidated", metadata={
        "organization_id": user.organization_id, "user_id": user.id,
    })
    return {"status": "password_changed", "signed_out": True}


class RecoveryRequest(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)


class RecoveryConfirmRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@app.post("/api/v1/auth/recovery/request", tags=["identity"])
def request_password_recovery(request: RecoveryRequest):
    with get_session_factory().begin() as session:
        user = session.query(User).filter_by(email=request.email.strip().lower()).first()
        if user is not None and user.is_active:
            token = secrets.token_urlsafe(32)
            recovery = PasswordRecoveryToken(
                id=str(uuid.uuid4()), user_id=user.id,
                token_digest=hashlib.sha256(token.encode()).hexdigest(),
                expires_at=time.time() + 3600,
            )
            session.add(recovery)
    record_event("password_recovery_requested", "Password recovery requested", metadata={
        "email": request.email.strip().lower(),
    })
    return {"status": "If the account exists, recovery instructions are available."}


@app.post("/api/v1/auth/recovery/confirm", tags=["identity"])
def confirm_password_recovery(request: RecoveryConfirmRequest):
    digest = hashlib.sha256(request.token.encode()).hexdigest()
    with get_session_factory().begin() as session:
        recovery = session.query(PasswordRecoveryToken).filter_by(token_digest=digest).first()
        if (recovery is None or recovery.used_at is not None or recovery.expires_at <= time.time()):
            raise HTTPException(status_code=400, detail="Recovery token is invalid or expired")
        user = session.get(User, recovery.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=400, detail="Recovery token is invalid")
        user.password_hash = hash_password(request.new_password)
        user.token_version += 1
        recovery.used_at = time.time()
    record_event("password_recovery_completed", "Password recovered and sessions invalidated", metadata={
        "user_id": user.id,
    })
    return {"status": "password_recovered", "signed_out": True}


class MfaCodeRequest(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$", min_length=6, max_length=6)


@app.post("/api/v1/auth/mfa/setup", tags=["identity"])
def setup_mfa(user: User = Depends(current_user)):
    secret = generate_mfa_secret()
    with get_session_factory().begin() as session:
        account = session.get(User, user.id)
        account.mfa_secret_hash = secret
    issuer = "Industrial-OS-Designer"
    uri = f"otpauth://totp/{issuer}:{quote(user.email)}?secret={secret}&issuer={quote(issuer)}"
    return {"secret": secret, "otpauth_uri": uri, "enabled": False}


@app.post("/api/v1/auth/mfa/enable", tags=["identity"])
def enable_mfa(request: MfaCodeRequest, user: User = Depends(current_user)):
    with get_session_factory().begin() as session:
        account = session.get(User, user.id)
        if not account.mfa_secret_hash or not verify_totp(account.mfa_secret_hash, request.code):
            raise HTTPException(status_code=400, detail="Invalid authenticator code")
        account.mfa_enabled = True
        codes = [secrets.token_hex(5).upper() for _ in range(10)]
        account.recovery_codes_hash = [hash_recovery_code(code) for code in codes]
        account.token_version += 1
    record_event("mfa_enabled", "MFA enabled for account", metadata={"user_id": user.id})
    return {"status": "mfa_enabled", "recovery_codes": codes}


@app.post("/api/v1/auth/mfa/disable", tags=["identity"])
def disable_mfa(request: MfaCodeRequest, user: User = Depends(current_user)):
    with get_session_factory().begin() as session:
        account = session.get(User, user.id)
        if not account.mfa_secret_hash or not verify_totp(account.mfa_secret_hash, request.code):
            raise HTTPException(status_code=400, detail="Invalid authenticator code")
        account.mfa_enabled = False
        account.mfa_secret_hash = None
        account.recovery_codes_hash = None
        account.token_version += 1
    record_event("mfa_disabled", "MFA disabled for account", metadata={"user_id": user.id})
    return {"status": "mfa_disabled", "signed_out": True}


@app.get("/api/v1/auth/me", tags=["identity"])
def who_am_i(user: User = Depends(current_user)):
    with get_session_factory()() as session:
        organization = session.get(Organization, user.organization_id)
        return {"id": user.id, "email": user.email, "role": user.role,
                "organization": {"id": user.organization_id,
                                 "name": organization.name if organization else "Unavailable"}}


class MemberCreateRequest(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=12, max_length=256)
    role: str = "viewer"


@app.post("/api/v1/organization/members", tags=["identity"])
def create_member(request: MemberCreateRequest, admin: User = Depends(require_role("admin"))):
    if request.role not in {"engineer", "viewer"}:
        raise HTTPException(status_code=422, detail="Role must be engineer or viewer")
    email = request.email.strip().lower()
    with get_session_factory().begin() as session:
        if session.query(User).filter_by(email=email).first():
            raise HTTPException(status_code=409, detail="Email is already registered")
        member = User(id=str(uuid.uuid4()), email=email, password_hash=hash_password(request.password),
                      organization_id=admin.organization_id, role=request.role)
        session.add(member)
        session.flush()
        output = {"id": member.id, "email": member.email, "role": member.role}
    record_event("organization_member_created", "Organization member account created", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id,
        "member_id": output["id"], "role": output["role"],
    })
    return output


@app.get("/api/v1/organization/members", tags=["identity"])
def list_members(admin: User = Depends(require_role("admin"))):
    with get_session_factory()() as session:
        members = session.query(User).filter_by(organization_id=admin.organization_id).order_by(User.email).all()
        return {"members": [{"id": item.id, "email": item.email, "role": item.role,
                             "is_active": item.is_active} for item in members]}


@app.post("/api/v1/organization/members/{member_id}/deactivate", tags=["identity"])
def deactivate_member(member_id: str, admin: User = Depends(require_role("admin"))):
    if member_id == admin.id:
        raise HTTPException(status_code=409, detail="An admin cannot deactivate their own account")
    with get_session_factory().begin() as session:
        member = session.get(User, member_id)
        if member is None or member.organization_id != admin.organization_id:
            raise HTTPException(status_code=404, detail="Organization member not found")
        if member.role == "admin" and member.is_active:
            active_admins = session.scalar(select(func.count()).select_from(User).where(
                User.organization_id == admin.organization_id, User.role == "admin", User.is_active.is_(True)
            )) or 0
            if active_admins <= 1:
                raise HTTPException(status_code=409, detail="The last active organization admin cannot be deactivated")
        member.is_active = False
    record_event("organization_member_deactivated", "Organization member deactivated", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id, "member_id": member_id,
    })
    return {"id": member_id, "is_active": False}


class MemberRoleRequest(BaseModel):
    role: Literal["admin", "engineer", "viewer"]


@app.put("/api/v1/organization/members/{member_id}/role", tags=["identity"])
def assign_member_role(member_id: str, request: MemberRoleRequest, admin: User = Depends(require_role("admin"))):
    with get_session_factory().begin() as session:
        member = session.get(User, member_id)
        if member is None or member.organization_id != admin.organization_id:
            raise HTTPException(status_code=404, detail="Organization member not found")
        member.role = request.role
        member.token_version += 1
    record_event("organization_member_role_changed", "Organization member role changed", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id,
        "member_id": member_id, "role": request.role,
    })
    return {"id": member_id, "role": request.role}


@app.delete("/api/v1/organization/members/{member_id}", tags=["identity"])
def remove_member(member_id: str, admin: User = Depends(require_role("admin"))):
    if member_id == admin.id:
        raise HTTPException(status_code=409, detail="An admin cannot remove their own account")
    with get_session_factory().begin() as session:
        member = session.get(User, member_id)
        if member is None or member.organization_id != admin.organization_id:
            raise HTTPException(status_code=404, detail="Organization member not found")
        if member.role == "admin":
            active_admins = session.scalar(select(func.count()).select_from(User).where(
                User.organization_id == admin.organization_id, User.role == "admin", User.is_active.is_(True)
            )) or 0
            if active_admins <= 1:
                raise HTTPException(status_code=409, detail="The last active organization admin cannot be removed")
        member.is_active = False
        member.token_version += 1
    record_event("organization_member_removed", "Organization member removed", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id, "member_id": member_id,
    })
    return {"id": member_id, "removed": True}


class InvitationRequest(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    role: Literal["engineer", "viewer", "admin"] = "engineer"
    expires_in_hours: int = Field(default=72, ge=1, le=720)


@app.post("/api/v1/organization/invitations", tags=["identity"])
def create_invitation(request: InvitationRequest, admin: User = Depends(require_role("admin"))):
    email = request.email.strip().lower()
    token = secrets.token_urlsafe(48)
    invitation = OrganizationInvitation(
        id=str(uuid.uuid4()), organization_id=admin.organization_id, email=email,
        role=request.role, token_digest=hashlib.sha256(token.encode()).hexdigest(),
        invited_by=admin.id, expires_at=time.time() + request.expires_in_hours * 3600,
    )
    with get_session_factory().begin() as session:
        session.add(invitation)
    record_event("organization_invitation_created", "Organization invitation created", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id,
        "email": email, "role": request.role,
    })
    return {"id": invitation.id, "email": email, "role": request.role,
            "expires_at": invitation.expires_at, "token": token}


@app.get("/api/v1/organization/invitations", tags=["identity"])
def list_invitations(admin: User = Depends(require_role("admin"))):
    with get_session_factory()() as session:
        rows = session.query(OrganizationInvitation).filter_by(
            organization_id=admin.organization_id
        ).order_by(OrganizationInvitation.created_at.desc()).all()
        return {"invitations": [{
            "id": row.id, "email": row.email, "role": row.role,
            "expires_at": row.expires_at, "revoked_at": row.revoked_at,
            "accepted_at": row.accepted_at,
        } for row in rows]}


@app.post("/api/v1/organization/invitations/{invitation_id}/revoke", tags=["identity"])
def revoke_invitation(invitation_id: str, admin: User = Depends(require_role("admin"))):
    with get_session_factory().begin() as session:
        row = session.get(OrganizationInvitation, invitation_id)
        if row is None or row.organization_id != admin.organization_id:
            raise HTTPException(status_code=404, detail="Invitation not found")
        if row.accepted_at is not None:
            raise HTTPException(status_code=409, detail="Accepted invitations cannot be revoked")
        row.revoked_at = time.time()
    record_event("organization_invitation_revoked", "Organization invitation revoked", metadata={
        "organization_id": admin.organization_id, "actor_user_id": admin.id,
        "invitation_id": invitation_id,
    })
    return {"id": invitation_id, "revoked": True}


class InvitationAcceptRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    password: str = Field(min_length=12, max_length=256)


@app.post("/api/v1/organization/invitations/accept", tags=["identity"])
def accept_invitation(request: InvitationAcceptRequest):
    digest = hashlib.sha256(request.token.encode()).hexdigest()
    now = time.time()
    with get_session_factory().begin() as session:
        row = session.query(OrganizationInvitation).filter_by(token_digest=digest).first()
        if (row is None or row.revoked_at is not None or row.accepted_at is not None or
                row.expires_at <= now):
            raise HTTPException(status_code=400, detail="Invitation is invalid, expired or already used")
        existing = session.query(User).filter_by(email=row.email).first()
        if existing is not None:
            raise HTTPException(status_code=409, detail="Email is already registered")
        user = User(id=str(uuid.uuid4()), email=row.email, password_hash=hash_password(request.password),
                    organization_id=row.organization_id, role=row.role)
        row.accepted_at = now
        session.add(user)
        session.flush()
        token = create_access_token(user)
    record_event("organization_invitation_accepted", "Organization invitation accepted", metadata={
        "organization_id": row.organization_id, "invitation_id": row.id, "user_id": user.id,
    })
    return {"access_token": token, "token_type": "bearer",
            "user": {"id": user.id, "email": user.email, "role": user.role}}


class OwnershipTransferRequest(BaseModel):
    new_owner_member_id: str = Field(min_length=1, max_length=36)


@app.post("/api/v1/organization/ownership-transfer", tags=["identity"])
def transfer_organization_ownership(request: OwnershipTransferRequest, admin: User = Depends(require_role("admin"))):
    with get_session_factory().begin() as session:
        member = session.get(User, request.new_owner_member_id)
        if member is None or member.organization_id != admin.organization_id or not member.is_active:
            raise HTTPException(status_code=404, detail="Active organization member not found")
        if member.id == admin.id:
            raise HTTPException(status_code=409, detail="The current owner is already selected")
        member.role = "admin"
        member.token_version += 1
        admin.role = "engineer"
        admin.token_version += 1
    record_event("organization_ownership_transferred", "Organization ownership transferred", metadata={
        "organization_id": admin.organization_id, "previous_owner_id": admin.id,
        "new_owner_id": member.id,
    })
    return {"previous_owner_id": admin.id, "new_owner_id": member.id, "status": "ownership_transferred"}


@app.get("/api/v1/organization/equipment", tags=["equipment"])
def list_equipment_catalogue(route: str | None = None, stage: str | None = None,
                             search: str | None = None, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        records = session.scalars(select(OrganizationEquipment).where(
            OrganizationEquipment.organization_id == user.organization_id
        ).order_by(OrganizationEquipment.name).limit(500)).all()
        result = []
        for item in records:
            record = item.record
            if route and route not in record.get("applicable_routes", []):
                continue
            if stage and stage.casefold() not in {x.casefold() for x in record.get("applicable_stages", [])}:
                continue
            if search and search.casefold() not in str(record).casefold():
                continue
            result.append({"id": item.id, "created_by": item.created_by, **record})
        return {"items": result}


@app.post("/api/v1/organization/equipment", tags=["equipment"])
def create_equipment_catalogue_item(request: EquipmentCatalogInput,
                                    user: User = Depends(require_role("admin", "engineer"))):
    record = request.model_dump(mode="json")
    item = OrganizationEquipment(organization_id=user.organization_id, name=request.name,
                                 category=request.category, record=record, created_by=user.id)
    with get_session_factory().begin() as session:
        session.add(item)
        session.flush()
        output = {"id": item.id, "created_by": user.id, **record}
    record_event("organization_equipment_added", "Organization equipment record added", metadata={
        "organization_id": user.organization_id, "user_id": user.id, "equipment_id": output["id"]})
    return output


@app.get("/api/v1/organization/equipment/{equipment_id}", tags=["equipment"])
def get_equipment_catalogue_item(equipment_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        item = session.get(OrganizationEquipment, equipment_id)
        if item is None or item.organization_id != user.organization_id:
            raise HTTPException(status_code=404, detail="Equipment record not found")
        return {"id": item.id, "created_by": item.created_by, **item.record}


@app.put("/api/v1/organization/equipment/{equipment_id}", tags=["equipment"])
def update_equipment_catalogue_item(equipment_id: str, request: EquipmentCatalogInput,
                                    user: User = Depends(require_role("admin", "engineer"))):
    with get_session_factory().begin() as session:
        item = session.get(OrganizationEquipment, equipment_id)
        if item is None or item.organization_id != user.organization_id:
            raise HTTPException(status_code=404, detail="Equipment record not found")
        item.name = request.name
        item.category = request.category
        item.record = request.model_dump(mode="json")
        session.flush()
        output = {"id": item.id, "created_by": item.created_by, **item.record}
    record_event("organization_equipment_updated", "Organization equipment record updated", metadata={
        "organization_id": user.organization_id, "user_id": user.id, "equipment_id": equipment_id})
    return output


@app.post("/api/v1/projects/{project_id}/energy/calculate", tags=["energy"])
def calculate_project_energy(project_id: str, profile: EnergyProfile,
                             user: User = Depends(require_role("admin", "engineer"))):
    result = calculate_energy_profile(profile)
    snapshot = profile.model_dump(mode="json")
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        latest = session.scalar(select(FactoryEnergyStudy.study_revision).where(
            FactoryEnergyStudy.project_id == project_id
        ).order_by(FactoryEnergyStudy.study_revision.desc()).limit(1)) or 0
    study = FactoryEnergyStudy(project_id=project_id, study_revision=latest + 1,
                               input_snapshot=snapshot, result_snapshot=result, created_by=user.id)
    with get_session_factory().begin() as session:
        session.add(study)
        session.flush()
        result["study_id"] = study.id
        result["study_revision"] = study.study_revision
    record_event("factory_energy_calculated", "Project energy profile calculated", metadata={
        "project_id": project_id, "organization_id": user.organization_id,
        "user_id": user.id, "study_revision": latest + 1,
    })
    return result


@app.get("/api/v1/projects/{project_id}/energy/studies", tags=["energy"])
def list_project_energy_studies(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(select(FactoryEnergyStudy).where(
            FactoryEnergyStudy.project_id == project_id
        ).order_by(FactoryEnergyStudy.study_revision.desc())).all()
        return {"studies": [{"id": item.id, "study_revision": item.study_revision,
                             "input": item.input_snapshot, "result": item.result_snapshot,
                             "created_by": item.created_by,
                             "created_at": item.created_at.isoformat() if item.created_at else None}
                            for item in items]}


@app.post("/api/v1/projects/{project_id}/lifecycle/calculate", tags=["economics"])
def calculate_project_lifecycle(project_id: str, request: LifecycleStudyRequest,
                                user: User = Depends(require_role("admin", "engineer"))):
    result = calculate_lifecycle(request)
    snapshot = request.model_dump(mode="json")
    with get_session_factory().begin() as session:
        project_for_user(session, project_id, user)
        latest = session.scalar(select(FactoryLifecycleStudy.study_revision).where(
            FactoryLifecycleStudy.project_id == project_id
        ).order_by(FactoryLifecycleStudy.study_revision.desc()).limit(1)) or 0
        study = FactoryLifecycleStudy(project_id=project_id, study_revision=latest + 1,
                                      input_snapshot=snapshot, result_snapshot=result, created_by=user.id)
        session.add(study)
        session.flush()
        result["study_id"] = study.id
        result["study_revision"] = study.study_revision
    record_event("factory_lifecycle_calculated", "Project lifecycle economics calculated", metadata={
        "project_id": project_id, "organization_id": user.organization_id,
        "user_id": user.id, "study_revision": latest + 1,
    })
    return result


@app.get("/api/v1/projects/{project_id}/lifecycle/studies", tags=["economics"])
def list_project_lifecycle_studies(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(select(FactoryLifecycleStudy).where(
            FactoryLifecycleStudy.project_id == project_id
        ).order_by(FactoryLifecycleStudy.study_revision.desc())).all()
        return {"studies": [{"id": item.id, "study_revision": item.study_revision,
                             "input": item.input_snapshot, "result": item.result_snapshot,
                             "created_by": item.created_by,
                             "created_at": item.created_at.isoformat() if item.created_at else None}
                            for item in items]}


@app.post("/api/v1/projects/{project_id}/it-ot/architecture", tags=["engineering"])
def generate_project_it_ot_architecture(project_id: str, request: ITOTArchitectureRequest,
                                         user: User = Depends(require_role("admin", "engineer"))):
    with get_session_factory()() as session:
        project = project_for_user(session, project_id, user)
        request.existing_factory = project.mode == "existing"
    result = generate_it_ot_architecture(request)
    record_event("factory_it_ot_architecture_generated", "Preliminary IT/OT architecture generated", metadata={
        "project_id": project_id, "organization_id": user.organization_id, "user_id": user.id,
        "component_count": len(result["components"]),
    })
    return result


def project_for_user(session, project_id: str, user: User) -> FactoryProject:
    project = session.get(FactoryProject, project_id)
    if project is None or project.organization_id != user.organization_id:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@app.get("/api/v1/projects", tags=["projects"])
def list_projects(user: User = Depends(current_user)):
    with get_session_factory()() as session:
        projects = session.scalars(select(FactoryProject).where(FactoryProject.organization_id == user.organization_id)
                                   .order_by(FactoryProject.created_at.desc())).all()
        return {"projects": [serialize_project(p) for p in projects]}


def serialize_project(project: FactoryProject) -> dict:
    return {"id": project.id, "name": project.name, "mode": project.mode, "industry": project.industry,
            "route": project.route, "location": project.location, "status": project.status,
            "created_at": project.created_at.isoformat() if project.created_at else None,
            "calculation_version": project.calculation_version, "input_revision": project.input_revision}


@app.post("/api/v1/projects", tags=["projects"])
def create_project(request: ProjectCreate, user: User = Depends(require_role("admin", "engineer"))):
    if request.route not in PROCESS_CATALOG:
        raise HTTPException(status_code=422, detail="Unknown process route")
    if request.route != "steel_re_rolling":
        raise HTTPException(status_code=422, detail="This route is research-stage and cannot be calculated yet")
    project = FactoryProject(organization_id=user.organization_id, name=request.name, mode=request.mode, industry=request.industry,
                             route=request.route, location=request.location, status="intake")
    with get_session_factory().begin() as session:
        session.add(project)
        session.flush()
        result = serialize_project(project)
    record_event("factory_project_created", "Factory project created", metadata={"project_id": result["id"], "mode": result["mode"]})
    return result


@app.get("/api/v1/projects/{project_id}", tags=["projects"])
def get_project(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project = project_for_user(session, project_id, user)
        return {**serialize_project(project), "inputs": project.inputs, "assumptions": project.assumptions}


@app.get("/api/v1/projects/{project_id}/draft", tags=["projects"])
def get_project_draft(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project = project_for_user(session, project_id, user)
        revision = session.scalars(
            select(FactoryDraftRevision).where(FactoryDraftRevision.project_id == project_id)
            .order_by(FactoryDraftRevision.draft_revision.desc()).limit(1)
        ).first()
        return {"project_id": project_id, "draft_revision": project.draft_revision,
                "draft": revision.draft_snapshot if revision else None,
                "created_at": revision.created_at.isoformat() if revision and revision.created_at else None}


@app.get("/api/v1/projects/{project_id}/draft/revisions", tags=["projects"])
def list_project_draft_revisions(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(
            select(FactoryDraftRevision).where(FactoryDraftRevision.project_id == project_id)
            .order_by(FactoryDraftRevision.draft_revision.desc())
        ).all()
        return {"revisions": [{"draft_revision": item.draft_revision, "schema_version": item.schema_version,
                               "created_by": item.created_by,
                               "created_at": item.created_at.isoformat() if item.created_at else None,
                               "draft": item.draft_snapshot} for item in items]}


@app.put("/api/v1/projects/{project_id}/draft", tags=["projects"])
def save_project_draft(project_id: str, request: ProjectDraftRequest,
                       user: User = Depends(require_role("admin", "engineer"))):
    snapshot = request.model_dump(mode="json")
    with get_session_factory().begin() as session:
        project = project_for_user(session, project_id, user)
        project.draft_revision += 1
        revision = FactoryDraftRevision(project_id=project_id, draft_revision=project.draft_revision,
                                        schema_version=request.schema_version, draft_snapshot=snapshot,
                                        created_by=user.id)
        session.add(revision)
        session.flush()
        output = {"project_id": project_id, "draft_revision": project.draft_revision,
                  "draft": snapshot, "created_at": revision.created_at.isoformat() if revision.created_at else None}
    record_event("factory_draft_saved", "Project draft revision saved", metadata={
        "project_id": project_id, "organization_id": user.organization_id,
        "user_id": user.id, "draft_revision": output["draft_revision"],
    })
    return output


@app.post("/api/v1/projects/{project_id}/operating-system/discover", tags=["projects"])
def generate_operating_system_discovery(
    project_id: str,
    request: OperatingSystemDiscoveryRequest,
    user: User = Depends(require_role("admin", "engineer")),
):
    discovery = request.model_dump(mode="json")
    architecture = build_as_is_architecture(request)
    with get_session_factory().begin() as session:
        project = project_for_user(session, project_id, user)
        previous = session.scalars(
            select(FactoryDraftRevision)
            .where(FactoryDraftRevision.project_id == project_id)
            .order_by(FactoryDraftRevision.draft_revision.desc())
            .limit(1)
        ).first()
        previous_snapshot = previous.draft_snapshot if previous else {}
        if not isinstance(previous_snapshot, dict):
            previous_snapshot = {}
        profile = previous_snapshot.get("profile", {})
        profile = dict(profile) if isinstance(profile, dict) else {}
        profile["data_mode"] = request.data_mode
        profile["operating_system_discovery"] = discovery
        profile["as_is_architecture"] = architecture
        snapshot = {
            "schema_version": previous_snapshot.get("schema_version", "project-draft-1.0"),
            "profile": profile,
            "evidence": previous_snapshot.get("evidence", []),
        }
        project.draft_revision += 1
        revision = FactoryDraftRevision(
            project_id=project_id,
            draft_revision=project.draft_revision,
            schema_version=snapshot["schema_version"],
            draft_snapshot=snapshot,
            created_by=user.id,
        )
        session.add(revision)
        session.flush()
        output = {
            "project_id": project_id,
            "draft_revision": project.draft_revision,
            "architecture": architecture,
            "created_at": revision.created_at.isoformat() if revision.created_at else None,
        }
    record_event("operating_system_discovery_generated", "AS-IS operating system map generated", metadata={
        "project_id": project_id,
        "organization_id": user.organization_id,
        "user_id": user.id,
        "draft_revision": output["draft_revision"],
        "data_mode": request.data_mode,
    })
    return output


@app.post("/api/v1/projects/{project_id}/operating-system/generations", tags=["projects"])
def generate_operating_system_package(
    project_id: str,
    user: User = Depends(require_role("admin", "engineer")),
):
    with get_session_factory().begin() as session:
        project = project_for_user(session, project_id, user)
        project = session.scalar(
            select(FactoryProject)
            .where(FactoryProject.id == project.id)
            .with_for_update()
        )
        draft = session.scalars(
            select(FactoryDraftRevision)
            .where(FactoryDraftRevision.project_id == project_id)
            .order_by(FactoryDraftRevision.draft_revision.desc())
            .limit(1)
        ).first()
        profile = (draft.draft_snapshot or {}).get("profile", {}) if draft else {}
        profile = profile if isinstance(profile, dict) else {}
        discovery_snapshot = profile.get("operating_system_discovery")
        if not isinstance(discovery_snapshot, dict):
            raise HTTPException(
                status_code=409,
                detail="Save company discovery before generating the operating-system package.",
            )
        try:
            discovery = OperatingSystemDiscoveryRequest.model_validate(discovery_snapshot)
        except ValidationError as error:
            raise HTTPException(
                status_code=409,
                detail="Saved discovery is invalid. Review and save the discovery form again.",
            ) from error

        as_is = build_as_is_architecture(discovery)
        target = build_target_operating_system(discovery, as_is)
        calculation_record = session.scalars(
            select(FactoryCalculation)
            .where(FactoryCalculation.project_id == project_id)
            .order_by(FactoryCalculation.input_revision.desc())
            .limit(1)
        ).first()
        calculation = None
        if calculation_record:
            calculation = {
                "input_revision": calculation_record.input_revision,
                "input": calculation_record.input_snapshot,
                "result": calculation_record.result_snapshot,
            }
        energy_record = session.scalars(
            select(FactoryEnergyStudy)
            .where(FactoryEnergyStudy.project_id == project_id)
            .order_by(FactoryEnergyStudy.study_revision.desc())
            .limit(1)
        ).first()
        lifecycle_record = session.scalars(
            select(FactoryLifecycleStudy)
            .where(FactoryLifecycleStudy.project_id == project_id)
            .order_by(FactoryLifecycleStudy.study_revision.desc())
            .limit(1)
        ).first()
        lifecycle = None
        if lifecycle_record:
            lifecycle = {
                "study_revision": lifecycle_record.study_revision,
                "input": lifecycle_record.input_snapshot,
                "result": lifecycle_record.result_snapshot,
            }
        latest_revision = session.scalar(
            select(func.max(FactoryOperatingSystemGeneration.generation_revision))
            .where(FactoryOperatingSystemGeneration.project_id == project_id)
        ) or 0
        generation_revision = latest_revision + 1
        generation_id = str(uuid.uuid4())
        project_snapshot = serialize_project(project)
        project_snapshot["input_revision"] = (
            calculation_record.input_revision if calculation_record else project.input_revision
        )
        package, manifest = build_operating_system_bundle(
            project=project_snapshot,
            discovery=discovery.model_dump(mode="json"),
            as_is_architecture=as_is,
            target_architecture=target,
            profile=profile,
            draft_revision=draft.draft_revision if draft else 0,
            input_revision=project_snapshot["input_revision"],
            generation_id=generation_id,
            generation_revision=generation_revision,
            calculation=calculation,
            lifecycle=lifecycle,
            energy_revision=energy_record.study_revision if energy_record else None,
        )
        if len(package) > MAX_OPERATING_SYSTEM_PACKAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Generated package exceeds the 20 MiB limit. Reduce the project data and try again.",
            )
        cost_scope = build_cost_scope(project_snapshot, profile, calculation, lifecycle)
        result_snapshot = {
            "schema_version": "operating-system-package-result-1.0",
            "manifest": manifest,
            "target_architecture": target,
            "cost_scope": cost_scope,
        }
        generation = FactoryOperatingSystemGeneration(
            id=generation_id,
            project_id=project_id,
            generation_revision=generation_revision,
            source_draft_revision=draft.draft_revision if draft else 0,
            source_input_revision=project_snapshot["input_revision"],
            source_energy_revision=energy_record.study_revision if energy_record else None,
            source_lifecycle_revision=lifecycle_record.study_revision if lifecycle_record else None,
            result_snapshot=result_snapshot,
            artifact_sha256=hashlib.sha256(package).hexdigest(),
            artifact_blob=encrypt_document(package, generation_id),
            created_by=user.id,
        )
        session.add(generation)
        session.flush()
        output = {
            "id": generation.id,
            "generation_revision": generation.generation_revision,
            "source_draft_revision": generation.source_draft_revision,
            "source_input_revision": generation.source_input_revision,
            "source_energy_revision": generation.source_energy_revision,
            "source_lifecycle_revision": generation.source_lifecycle_revision,
            "artifact_sha256": generation.artifact_sha256,
            "download_url": (
                f"/api/v1/projects/{project_id}/operating-system/generations/{generation.id}/download"
            ),
            "result": result_snapshot,
            "created_at": generation.created_at.isoformat() if generation.created_at else None,
        }
    record_event("operating_system_package_generated", "Operating-system review package generated", metadata={
        "project_id": project_id,
        "organization_id": user.organization_id,
        "user_id": user.id,
        "generation_id": output["id"],
        "generation_revision": output["generation_revision"],
        "draft_revision": output["source_draft_revision"],
        "input_revision": output["source_input_revision"],
    })
    return output


@app.get("/api/v1/projects/{project_id}/operating-system/generations", tags=["projects"])
def list_operating_system_generations(
    project_id: str,
    user: User = Depends(current_user),
):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(
            select(FactoryOperatingSystemGeneration)
            .where(FactoryOperatingSystemGeneration.project_id == project_id)
            .order_by(FactoryOperatingSystemGeneration.generation_revision.desc())
        ).all()
        return {
            "generations": [
                {
                    "id": item.id,
                    "generation_revision": item.generation_revision,
                    "source_draft_revision": item.source_draft_revision,
                    "source_input_revision": item.source_input_revision,
                    "source_energy_revision": item.source_energy_revision,
                    "source_lifecycle_revision": item.source_lifecycle_revision,
                    "artifact_sha256": item.artifact_sha256,
                    "created_by": item.created_by,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in items
            ],
        }


@app.get(
    "/api/v1/projects/{project_id}/operating-system/generations/{generation_id}/download",
    tags=["projects"],
)
def download_operating_system_package(
    project_id: str,
    generation_id: str,
    user: User = Depends(current_user),
):
    with get_session_factory()() as session:
        project = project_for_user(session, project_id, user)
        generation = session.get(FactoryOperatingSystemGeneration, generation_id)
        if generation is None or generation.project_id != project_id:
            raise HTTPException(status_code=404, detail="Operating-system package not found")
        encrypted = generation.artifact_blob
        artifact_id = generation.id
        revision = generation.generation_revision
        digest = generation.artifact_sha256
        project_name = project.name
    package = decrypt_document(encrypted, artifact_id)
    if hashlib.sha256(package).hexdigest() != digest:
        raise HTTPException(status_code=500, detail="Stored operating-system package failed integrity verification.")
    return Response(
        content=package,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{package_filename(project_name, revision)}"',
            "Cache-Control": "private, no-store",
            "ETag": f'"{digest}"',
        },
    )


@app.get("/api/v1/demo/operating-system-package", tags=["demo"])
def download_synthetic_demo_operating_system_package():
    package = build_synthetic_demo_bundle()
    return Response(
        content=package,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="industrial-os-synthetic-demo.zip"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/v1/demo/operating-system-preview", tags=["demo"])
def get_synthetic_demo_operating_system_preview():
    return build_synthetic_demo_operating_system_preview()


@app.post("/api/v1/projects/{project_id}/calculate", tags=["engineering"])
def calculate_project(project_id: str, case: RollingCase, user: User = Depends(require_role("admin", "engineer"))):
    result = calculate_rolling(case)
    with get_session_factory().begin() as session:
        project = project_for_user(session, project_id, user)
        if project.route != "steel_re_rolling":
            raise HTTPException(status_code=422, detail="No calculation engine exists for this route")
        project.input_revision += 1
        project.inputs = case.model_dump(mode="json")
        project.assumptions = [{"category": "engineering_limit", "source_type": "model_scope", "statement": item} for item in result["limitations"]]
        project.calculation_version = result["calculation_version"]
        project.status = "calculated" if result["capacity_feasible"] else "capacity_gap"
        result["project"] = serialize_project(project)
        calculation = FactoryCalculation(project_id=project.id, input_revision=project.input_revision,
                                         calculation_version=result["calculation_version"],
                                         input_snapshot=case.model_dump(mode="json"), result_snapshot=result.copy())
        session.add(calculation)
        session.flush()
        result["calculation_id"] = calculation.id
    record_event("factory_case_calculated", "Steel re-rolling case calculated", metadata={"project_id": project_id, "calculation_version": result["calculation_version"], "capacity_feasible": result["capacity_feasible"]})
    return result



@app.get("/api/v1/projects/{project_id}/calculations", tags=["engineering"])
def list_calculations(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        entries = session.scalars(select(FactoryCalculation).where(FactoryCalculation.project_id == project_id)
                                  .order_by(FactoryCalculation.input_revision.desc())).all()
        return {"calculations": [{"id": item.id, "input_revision": item.input_revision,
                                  "calculation_version": item.calculation_version,
                                  "created_at": item.created_at.isoformat() if item.created_at else None,
                                  "input_snapshot": item.input_snapshot,
                                  "result": item.result_snapshot}
                                 for item in entries]}


@app.post("/api/v1/projects/{project_id}/validation/evaluate", tags=["validation"])
async def evaluate_project_outputs(
    project_id: str,
    request: Request,
    filename: str = Query(min_length=1, max_length=255),
    user: User = Depends(require_role("admin", "engineer")),
):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)

    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=413, detail="Validation CSV exceeds 20 MiB limit")
        chunks.append(chunk)
    data = b"".join(chunks)
    safe_filename = Path(filename.replace("\\", "/")).name.strip()
    if not safe_filename or any(ord(char) < 32 for char in safe_filename):
        raise HTTPException(status_code=422, detail="Invalid validation CSV filename")
    try:
        validate_document(safe_filename, data)
        source = pd.read_csv(
            io.BytesIO(data),
            dtype=str,
            encoding="utf-8-sig",
            usecols=lambda column: column in REQUIRED_COLUMNS,
            nrows=MAX_VALIDATION_ROWS + 1,
        )
        if len(source) > MAX_VALIDATION_ROWS:
            raise HTTPException(status_code=413, detail="Validation CSV exceeds 100,000 rows")
        report = evaluate_prediction_evidence(source)
    except HTTPException:
        raise
    except (ValueError, pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    source_digest = hashlib.sha256(data).hexdigest()
    report["input_filename"] = safe_filename
    report["input_sha256"] = source_digest
    record_event("project_outputs_validated", "Project output evidence evaluated", metadata={
        "project_id": project_id,
        "organization_id": user.organization_id,
        "user_id": user.id,
        "input_sha256": source_digest,
        "rows": report["rows"],
        "status": report["status"],
    })
    return report


def serialize_document(item: FactoryDocument) -> dict:
    return {"id": item.id, "project_id": item.project_id, "name": item.original_name,
            "media_type": item.media_type, "size_bytes": item.size_bytes, "sha256": item.sha256,
            "scan_status": item.scan_status, "extraction_status": item.extraction_status,
            "uploaded_by": item.uploaded_by,
            "created_at": item.created_at.isoformat() if item.created_at else None}


@app.post("/api/v1/projects/{project_id}/documents", tags=["documents"])
async def upload_project_document(project_id: str, request: Request,
                                  filename: str = Query(min_length=1, max_length=255),
                                  user: User = Depends(require_role("admin", "engineer"))):
    if demo_preview_enabled():
        raise HTTPException(status_code=403, detail="Document uploads are disabled in the demo preview")
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=413, detail="Document exceeds 20 MiB limit")
        chunks.append(chunk)
    data = b"".join(chunks)
    filename = Path(filename.replace("\\", "/")).name.strip()
    if not filename or any(ord(char) < 32 for char in filename):
        raise HTTPException(status_code=422, detail="Invalid document filename")
    try:
        _, media_type = validate_document(filename, data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    digest = hashlib.sha256(data).hexdigest()
    with get_session_factory()() as session:
        duplicate = session.scalar(select(FactoryDocument).where(
            FactoryDocument.project_id == project_id, FactoryDocument.sha256 == digest
        ))
        if duplicate is not None:
            return {**serialize_document(duplicate), "duplicate": True}
    try:
        scan_status = scan_with_clamav(data)
    except (OSError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail="Malware scanner is unavailable; upload was not stored") from exc
    document_id = str(uuid.uuid4())
    storage_key = store_document(data, document_id)
    item = FactoryDocument(id=document_id, project_id=project_id, organization_id=user.organization_id,
                           original_name=filename, media_type=media_type, size_bytes=len(data),
                           sha256=digest, storage_key=storage_key,
                           scan_status=scan_status,
                           extraction_status="awaiting_scan" if scan_status != "clean" else "ready",
                           uploaded_by=user.id)
    try:
        with get_session_factory().begin() as session:
            session.add(item)
            session.flush()
            output = serialize_document(item)
    except IntegrityError:
        delete_document(storage_key)
        with get_session_factory()() as session:
            duplicate = session.scalar(select(FactoryDocument).where(
                FactoryDocument.project_id == project_id, FactoryDocument.sha256 == digest
            ))
        if duplicate is None:
            raise
        return {**serialize_document(duplicate), "duplicate": True}
    except Exception:
        delete_document(storage_key)
        raise
    record_event("project_document_uploaded", "Encrypted project document uploaded", metadata={
        "project_id": project_id, "organization_id": user.organization_id,
        "user_id": user.id, "document_id": document_id, "scan_status": scan_status,
    })
    return output


@app.get("/api/v1/projects/{project_id}/documents", tags=["documents"])
def list_project_documents(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(select(FactoryDocument).where(
            FactoryDocument.project_id == project_id,
            FactoryDocument.organization_id == user.organization_id,
        ).order_by(FactoryDocument.created_at.desc())).all()
        return {"documents": [serialize_document(item) for item in items]}


def get_document_for_user(document_id: str, user: User) -> FactoryDocument:
    with get_session_factory()() as session:
        item = session.get(FactoryDocument, document_id)
        if item is None or item.organization_id != user.organization_id:
            raise HTTPException(status_code=404, detail="Document not found")
        project_for_user(session, item.project_id, user)
        session.expunge(item)
        return item


@app.post("/api/v1/documents/{document_id}/scan", tags=["documents"])
def scan_project_document(document_id: str, user: User = Depends(require_role("admin", "engineer"))):
    item = get_document_for_user(document_id, user)
    try:
        status = scan_with_clamav(load_document(item.storage_key, item.id))
    except (OSError, TimeoutError) as exc:
        raise HTTPException(status_code=503, detail="Malware scanner is unavailable") from exc
    if status == "pending_scan":
        raise HTTPException(status_code=503, detail="Set CLAMAV_HOST before scanning quarantined documents")
    with get_session_factory().begin() as session:
        current = session.get(FactoryDocument, document_id)
        current.scan_status = status
        current.extraction_status = "ready" if status == "clean" else "blocked"
        return serialize_document(current)


@app.get("/api/v1/documents/{document_id}/extract", tags=["documents"])
def extract_project_document(document_id: str, user: User = Depends(require_role("admin", "engineer"))):
    item = get_document_for_user(document_id, user)
    if item.scan_status != "clean":
        raise HTTPException(status_code=409, detail="Document extraction is blocked until malware scanning passes")
    try:
        content = extract_document(load_document(item.storage_key, item.id), Path(item.original_name).suffix.lower())
    except Exception as exc:
        with get_session_factory().begin() as session:
            session.get(FactoryDocument, document_id).extraction_status = "failed"
        raise HTTPException(status_code=422, detail="Document could not be extracted") from exc
    import json
    with get_session_factory().begin() as session:
        reviewed = session.scalar(select(FactoryDocumentCandidate.id).where(
            FactoryDocumentCandidate.document_id == document_id,
            FactoryDocumentCandidate.decision != "pending",
        ).limit(1))
        if reviewed:
            raise HTTPException(status_code=409, detail="Reviewed candidates are immutable; upload a new document revision to reprocess")
        session.query(FactoryDocumentCandidate).filter_by(document_id=document_id).delete()
        for index, candidate in enumerate(content):
            normalized = json.loads(json.dumps(candidate, default=str))
            session.add(FactoryDocumentCandidate(
                document_id=document_id, project_id=item.project_id, candidate_index=index,
                source_location=str(candidate.get("source_location", f"item:{index + 1}")),
                content=normalized,
            ))
        session.get(FactoryDocument, document_id).extraction_status = "complete"
    with get_session_factory()() as session:
        saved = session.scalars(select(FactoryDocumentCandidate).where(
            FactoryDocumentCandidate.document_id == document_id
        ).order_by(FactoryDocumentCandidate.candidate_index)).all()
    return {"document_id": document_id, "scan_status": item.scan_status,
            "extraction_status": "complete", "candidates": [serialize_candidate(candidate) for candidate in saved],
            "review_required": True, "values_are_not_approved_inputs": True}


@app.post("/api/v1/documents/{document_id}/retry", tags=["documents"])
def retry_project_document(document_id: str, user: User = Depends(require_role("admin", "engineer"))):
    item = get_document_for_user(document_id, user)
    if item.extraction_status not in {"failed", "not_started", "ready"}:
        raise HTTPException(status_code=409, detail="Only failed or unstarted extraction can be retried")
    with get_session_factory().begin() as session:
        session.get(FactoryDocument, document_id).extraction_status = "retrying"
    record_event("project_document_retry_queued", "Document extraction retry requested", metadata={
        "organization_id": user.organization_id, "project_id": item.project_id,
        "document_id": document_id,
    })
    if item.scan_status == "clean":
        return extract_project_document(document_id, user)
    return {"document_id": document_id, "extraction_status": "retrying",
            "detail": "Scan must pass before extraction can retry"}


def serialize_candidate(candidate: FactoryDocumentCandidate) -> dict:
    return {"id": candidate.id, "candidate_index": candidate.candidate_index,
            "source_location": candidate.source_location, "content": candidate.content,
            "decision": candidate.decision, "decided_by": candidate.decided_by,
            "decided_at": candidate.decided_at.isoformat() if candidate.decided_at else None,
            "reviewer_note": candidate.reviewer_note}


class DocumentCandidateDecision(BaseModel):
    decision: str = Field(pattern="^(confirmed|rejected)$")
    source_type: Literal["customer_actual", "vendor_quote", "technical_datasheet", "meter_reading", "public_reference"] = "technical_datasheet"
    field_path: str | None = Field(default=None, min_length=1, max_length=240)
    value: object | None = None
    unit: str | None = Field(default=None, max_length=80)
    source_date: date | None = None
    reviewer_note: str | None = Field(default=None, max_length=1000)


@app.get("/api/v1/documents/{document_id}/candidates", tags=["documents"])
def list_document_candidates(document_id: str, user: User = Depends(current_user)):
    item = get_document_for_user(document_id, user)
    with get_session_factory()() as session:
        candidates = session.scalars(select(FactoryDocumentCandidate).where(
            FactoryDocumentCandidate.document_id == item.id
        ).order_by(FactoryDocumentCandidate.candidate_index)).all()
        return {"document_id": item.id, "candidates": [serialize_candidate(candidate) for candidate in candidates]}


@app.post("/api/v1/documents/{document_id}/candidates/{candidate_id}/decision", tags=["documents"])
def decide_document_candidate(document_id: str, candidate_id: str, request: DocumentCandidateDecision,
                              user: User = Depends(require_role("admin", "engineer"))):
    item = get_document_for_user(document_id, user)
    with get_session_factory().begin() as session:
        candidate = session.get(FactoryDocumentCandidate, candidate_id)
        if candidate is None or candidate.document_id != item.id or candidate.project_id != item.project_id:
            raise HTTPException(status_code=404, detail="Extraction candidate not found")
        if candidate.decision != "pending":
            raise HTTPException(status_code=409, detail="Candidate already has a review decision")
        if request.decision == "confirmed":
            if not request.field_path:
                raise HTTPException(status_code=422, detail="Confirmed values require a project field path")
            evidence = EvidenceValue(
                field_path=request.field_path, value=request.value if request.value is not None else candidate.content,
                unit=request.unit, source_type=request.source_type, state="verified",
                source_reference=f"document:{item.id}:{item.original_name}#{candidate.source_location}",
                source_date=request.source_date,
                reviewer=user.email,
            )
            project = project_for_user(session, item.project_id, user)
            previous = session.scalars(select(FactoryDraftRevision).where(
                FactoryDraftRevision.project_id == item.project_id
            ).order_by(FactoryDraftRevision.draft_revision.desc()).limit(1)).first()
            draft = previous.draft_snapshot if previous else {"schema_version": "project-draft-1.0", "profile": {}, "evidence": []}
            draft = dict(draft)
            draft["evidence"] = [*draft.get("evidence", []), evidence.model_dump(mode="json")]
            project.draft_revision += 1
            session.add(FactoryDraftRevision(
                project_id=item.project_id, draft_revision=project.draft_revision,
                schema_version=draft.get("schema_version", "project-draft-1.0"),
                draft_snapshot=draft, created_by=user.id,
            ))
        candidate.reviewer_note = request.reviewer_note
        candidate.decision = request.decision
        candidate.decided_by = user.id
        candidate.decided_at = datetime.now(UTC)
        session.flush()
        output = serialize_candidate(candidate)
        saved_draft_revision = project.draft_revision if request.decision == "confirmed" else None
    record_event("document_candidate_reviewed", "Extracted document candidate reviewed", metadata={
        "project_id": item.project_id, "organization_id": user.organization_id,
        "user_id": user.id, "document_id": item.id, "candidate_id": candidate_id,
        "decision": request.decision, "reviewer_note": request.reviewer_note,
    })
    return {"candidate": output, "draft_revision": saved_draft_revision}


@app.get("/api/v1/documents/{document_id}/download", tags=["documents"])
def download_project_document(document_id: str, user: User = Depends(current_user)):
    item = get_document_for_user(document_id, user)
    if item.scan_status != "clean":
        raise HTTPException(status_code=409, detail="Download is blocked until malware scanning passes")
    data = load_document(item.storage_key, item.id)
    return Response(data, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.original_name)}",
        "X-Content-Type-Options": "nosniff",
    })


@app.delete("/api/v1/documents/{document_id}", tags=["documents"])
def delete_project_document(document_id: str, user: User = Depends(require_role("admin", "engineer"))):
    item = get_document_for_user(document_id, user)
    with get_session_factory().begin() as session:
        project = project_for_user(session, item.project_id, user)
        previous = session.scalars(select(FactoryDraftRevision).where(
            FactoryDraftRevision.project_id == item.project_id
        ).order_by(FactoryDraftRevision.draft_revision.desc()).limit(1)).first()
        if previous:
            draft = dict(previous.draft_snapshot)
            evidence_rows = list(draft.get("evidence", []))
            source_prefix = f"document:{item.id}:{item.original_name}#"
            changed = False
            for evidence in evidence_rows:
                if evidence.get("source_reference", "").startswith(source_prefix) and evidence.get("state") == "verified":
                    evidence["state"] = "source_removed"
                    evidence["reviewer"] = user.email
                    changed = True
            if changed:
                draft["evidence"] = evidence_rows
                project.draft_revision += 1
                session.add(FactoryDraftRevision(
                    project_id=item.project_id, draft_revision=project.draft_revision,
                    schema_version=draft.get("schema_version", "project-draft-1.0"),
                    draft_snapshot=draft, created_by=user.id,
                ))
        session.query(FactoryDocumentCandidate).filter_by(document_id=document_id).delete()
        session.delete(session.get(FactoryDocument, document_id))
    delete_document(item.storage_key)
    record_event("project_document_deleted", "Project document deleted", metadata={
        "project_id": item.project_id, "organization_id": user.organization_id,
        "user_id": user.id, "document_id": document_id,
    })
    return {"deleted": True}


@app.post("/api/v1/projects/{project_id}/scenarios/generate", tags=["economics"])
def generate_project_scenarios(project_id: str, request: ScenarioGenerationRequest,
                               user: User = Depends(require_role("admin", "engineer"))):
    with get_session_factory()() as session:
        project = project_for_user(session, project_id, user)
        if project.route != "steel_re_rolling":
            raise HTTPException(status_code=422, detail="Scenario generation is only available for the supported steel re-rolling route")
        baseline = session.scalars(select(FactoryCalculation).where(
            FactoryCalculation.project_id == project_id
        ).order_by(FactoryCalculation.input_revision.desc()).limit(1)).first()
        if baseline is None:
            raise HTTPException(status_code=409, detail="Calculate and save a baseline before generating alternatives")
        draft = session.scalars(select(FactoryDraftRevision).where(
            FactoryDraftRevision.project_id == project_id
        ).order_by(FactoryDraftRevision.draft_revision.desc()).limit(1)).first()
        energy = session.scalars(select(FactoryEnergyStudy).where(
            FactoryEnergyStudy.project_id == project_id
        ).order_by(FactoryEnergyStudy.study_revision.desc()).limit(1)).first()
        catalogue = session.scalars(select(OrganizationEquipment).where(
            OrganizationEquipment.organization_id == user.organization_id
        )).all()
        catalogue_rows = [{"id": item.id, **item.record} for item in catalogue if item.record.get("is_active", True)]
        baseline_case = RollingCase.model_validate(baseline.input_snapshot)
        profile = (draft.draft_snapshot or {}).get("profile", {}) if draft else {}
        energy_input = energy.input_snapshot if energy else None
        latest_generation = session.scalar(select(FactoryScenarioGeneration.generation_revision).where(
            FactoryScenarioGeneration.project_id == project_id
        ).order_by(FactoryScenarioGeneration.generation_revision.desc()).limit(1)) or 0
        baseline_revision = baseline.input_revision
        draft_revision = draft.draft_revision if draft else 0
        energy_revision = energy.study_revision if energy else None
        project_mode = project.mode
    result = generate_alternatives(baseline_case, catalogue_rows, request, project_mode=project_mode,
                                   project_profile=profile, energy_input=energy_input)
    result["baseline_input_revision"] = baseline_revision
    result["draft_revision"] = draft_revision
    result["energy_study_revision"] = energy_revision
    with get_session_factory().begin() as session:
        generation = FactoryScenarioGeneration(
            project_id=project_id, generation_revision=latest_generation + 1,
            baseline_input_revision=baseline_revision, draft_revision=draft_revision,
            energy_study_revision=energy_revision,
            request_snapshot=request.model_dump(mode="json"), result_snapshot=result,
            created_by=user.id,
        )
        session.add(generation)
        session.flush()
        result["generation_id"] = generation.id
        result["generation_revision"] = generation.generation_revision
    record_event("factory_scenarios_generated", "Deterministic factory alternatives generated", metadata={
        "project_id": project_id, "organization_id": user.organization_id, "user_id": user.id,
        "generation_revision": latest_generation + 1, "baseline_revision": baseline_revision,
        "candidate_count": len(result["candidates"]),
    })
    return result


@app.get("/api/v1/projects/{project_id}/scenarios/generations", tags=["economics"])
def list_scenario_generations(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(select(FactoryScenarioGeneration).where(
            FactoryScenarioGeneration.project_id == project_id
        ).order_by(FactoryScenarioGeneration.generation_revision.desc())).all()
        return {"generations": [{"id": item.id, "generation_revision": item.generation_revision,
                                 "baseline_input_revision": item.baseline_input_revision,
                                 "draft_revision": item.draft_revision,
                                 "energy_study_revision": item.energy_study_revision,
                                 "request": item.request_snapshot, "result": item.result_snapshot,
                                 "created_by": item.created_by,
                                 "created_at": item.created_at.isoformat() if item.created_at else None}
                                for item in items]}


@app.post("/api/v1/projects/{project_id}/scenarios/generations/{generation_id}/compare", tags=["economics"])
def compare_generated_candidate(project_id: str, generation_id: str,
                                request: GeneratedScenarioComparisonRequest,
                                user: User = Depends(require_role("admin", "engineer"))):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        generation = session.get(FactoryScenarioGeneration, generation_id)
        if generation is None or generation.project_id != project_id:
            raise HTTPException(status_code=404, detail="Scenario generation not found")
        baseline = session.scalar(select(FactoryCalculation).where(
            FactoryCalculation.project_id == project_id,
            FactoryCalculation.input_revision == generation.baseline_input_revision,
        ))
        if baseline is None:
            raise HTTPException(status_code=409, detail="The saved baseline revision for this generation is unavailable")
        candidate = next((item for item in generation.result_snapshot.get("candidates", [])
                          if item.get("candidate_id") == request.candidate_id), None)
        if candidate is None:
            raise HTTPException(status_code=404, detail="Candidate is not part of this saved generation")
        baseline_case = RollingCase.model_validate(baseline.input_snapshot)
        candidate_case = RollingCase.model_validate(candidate["case"])
        baseline_revision = generation.baseline_input_revision
    compare_request = ProjectScenarioRequest(
        alternatives=[ScenarioInput(name=candidate["name"], case=candidate_case,
                                    initial_investment=request.candidate_initial_investment,
                                    investment_evidence=request.candidate_investment_evidence)],
        baseline_initial_investment=request.baseline_initial_investment,
        baseline_investment_evidence=request.baseline_investment_evidence,
        horizon_years=request.horizon_years, discount_rate=request.discount_rate,
        quality_equivalence_source=request.quality_equivalence_source,
        quality_equivalence_reviewer=request.quality_equivalence_reviewer,
        quality_equivalence_date=request.quality_equivalence_date,
    )
    result = compare_project_scenarios(baseline_case, compare_request)
    result["generation_id"] = generation_id
    result["candidate_id"] = request.candidate_id
    result["baseline_input_revision"] = baseline_revision
    snapshot = FactoryScenarioComparison(
        project_id=project_id, baseline_input_revision=baseline_revision,
        request_snapshot={"generation_id": generation_id, **compare_request.model_dump(mode="json")},
        result_snapshot=result,
    )
    with get_session_factory().begin() as session:
        session.add(snapshot)
        session.flush()
        result["comparison_id"] = snapshot.id
    record_event("factory_generated_scenario_compared", "Saved generated alternative compared", metadata={
        "project_id": project_id, "generation_id": generation_id, "candidate_id": request.candidate_id,
        "baseline_revision": baseline_revision, "user_id": user.id,
    })
    return result


@app.post("/api/v1/projects/{project_id}/scenarios/compare", tags=["economics"])
def compare_project(project_id: str, request: ProjectScenarioRequest,
                    user: User = Depends(require_role("admin", "engineer"))):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        baseline_record = session.scalars(
            select(FactoryCalculation).where(FactoryCalculation.project_id == project_id)
            .order_by(FactoryCalculation.input_revision.desc()).limit(1)
        ).first()
        if baseline_record is None:
            raise HTTPException(status_code=409, detail="Calculate and save a baseline before comparing alternatives")
        baseline_revision = baseline_record.input_revision
        baseline_case = RollingCase.model_validate(baseline_record.input_snapshot)
    result = compare_project_scenarios(baseline_case, request)
    snapshot = FactoryScenarioComparison(
        project_id=project_id, baseline_input_revision=baseline_revision,
        request_snapshot=request.model_dump(mode="json"), result_snapshot=result,
    )
    with get_session_factory().begin() as session:
        session.add(snapshot)
        session.flush()
        result["comparison_id"] = snapshot.id
    record_event("factory_scenarios_compared", "User-defined factory scenarios compared",
                 metadata={"project_id": project_id, "baseline_revision": baseline_revision,
                           "scenario_count": len(request.alternatives) + 1})
    return result


@app.get("/api/v1/projects/{project_id}/scenarios", tags=["economics"])
def list_scenario_comparisons(project_id: str, user: User = Depends(current_user)):
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        items = session.scalars(
            select(FactoryScenarioComparison).where(FactoryScenarioComparison.project_id == project_id)
            .order_by(FactoryScenarioComparison.created_at.desc())
        ).all()
        return {"comparisons": [{"id": item.id, "baseline_input_revision": item.baseline_input_revision,
                                 "created_at": item.created_at.isoformat() if item.created_at else None,
                                 "result": item.result_snapshot} for item in items]}


def _latest_project_outputs(project_id: str, user: User):
    with get_session_factory()() as session:
        project = session.get(FactoryProject, project_id)
        project = project_for_user(session, project_id, user)
        calc = session.scalars(
            select(FactoryCalculation).where(FactoryCalculation.project_id == project_id)
            .order_by(FactoryCalculation.input_revision.desc()).limit(1)
        ).first()
        if calc is None:
            raise HTTPException(status_code=409, detail="Calculate the project before exporting")
        comparison = session.scalars(
            select(FactoryScenarioComparison).where(FactoryScenarioComparison.project_id == project_id)
            .order_by(FactoryScenarioComparison.created_at.desc()).limit(1)
        ).first()
        return serialize_project(project), calc.input_snapshot, calc.result_snapshot, comparison.result_snapshot if comparison else None


def _latest_lifecycle_output(project_id: str, user: User) -> dict | None:
    with get_session_factory()() as session:
        project_for_user(session, project_id, user)
        item = session.scalars(select(FactoryLifecycleStudy).where(
            FactoryLifecycleStudy.project_id == project_id
        ).order_by(FactoryLifecycleStudy.study_revision.desc()).limit(1)).first()
        if item is None:
            return None
        return {"study_revision": item.study_revision, "input": item.input_snapshot,
                "result": item.result_snapshot}


@app.get("/api/v1/projects/{project_id}/exports/workbook", tags=["exports"])
def export_workbook(project_id: str, user: User = Depends(current_user)):
    project, inputs, result, comparison = _latest_project_outputs(project_id, user)
    payload = build_workbook(project, inputs, result, comparison, _latest_lifecycle_output(project_id, user))
    return Response(payload,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="factory-{project_id}-r{project["input_revision"]}.xlsx"'})


@app.get("/api/v1/projects/{project_id}/exports/report", tags=["exports"])
def export_report(project_id: str, user: User = Depends(current_user)):
    project, inputs, result, comparison = _latest_project_outputs(project_id, user)
    payload = build_pdf(project, inputs, result, comparison, _latest_lifecycle_output(project_id, user))
    return Response(payload, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="factory-{project_id}-r{project["input_revision"]}.pdf"'})


@app.get("/api/v1/metrics", include_in_schema=False)
def metrics():
    return {"status": "available", "note": "Legacy inference metrics are decommissioned; industrial calculation metrics are not yet configured."}
