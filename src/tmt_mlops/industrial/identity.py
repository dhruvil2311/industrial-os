from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import Float, Integer, JSON, String, case, delete
from sqlalchemy.orm import Mapped, mapped_column

from tmt_mlops.db.models import Base
from tmt_mlops.db.session import get_session_factory


class Organization(Base):
    __tablename__ = "organization"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)


class User(Base):
    __tablename__ = "app_user"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False, default="admin")
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    token_version: Mapped[int] = mapped_column(default=0, nullable=False)
    email_verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    mfa_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    mfa_secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recovery_codes_hash: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)


class RevokedAccessToken(Base):
    __tablename__ = "revoked_access_token"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[float] = mapped_column(nullable=False)
    revoked_at: Mapped[float] = mapped_column(nullable=False, default=time.time)


class LoginThrottle(Base):
    __tablename__ = "login_throttle"

    key_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failure_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    window_started: Mapped[float] = mapped_column(Float, nullable=False)
    locked_until: Mapped[float | None] = mapped_column(Float, nullable=True)


class PasswordRecoveryToken(Base):
    __tablename__ = "password_recovery_token"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
    used_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)


class OrganizationInvitation(Base):
    __tablename__ = "organization_invitation"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    role: Mapped[str] = mapped_column(String(24), nullable=False)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by: Mapped[str] = mapped_column(String(36), nullable=False)
    expires_at: Mapped[float] = mapped_column(Float, nullable=False)
    revoked_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    accepted_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)


def login_throttle_keys(email: str, remote_address: str) -> tuple[str, str]:
    return (hashlib.sha256(f"email\0{email.casefold()}".encode()).hexdigest(),
            hashlib.sha256(f"ip\0{remote_address}".encode()).hexdigest())


def login_is_limited(key_digests: tuple[str, str]) -> bool:
    with get_session_factory()() as session:
        now = time.time()
        return any(record and record.locked_until and record.locked_until > now
                   for record in (session.get(LoginThrottle, key) for key in key_digests))


def record_login_failure(key_digest: str, failure_limit: int = 5) -> None:
    now = time.time()
    cutoff = now - 900
    factory = get_session_factory()
    dialect = factory.kw.get("bind").dialect.name if factory.kw.get("bind") else ""
    with factory.begin() as session:
        table = LoginThrottle.__table__
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        elif dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            record = session.get(LoginThrottle, key_digest)
            if record is None:
                session.add(LoginThrottle(key_digest=key_digest, failure_count=1, failure_limit=failure_limit,
                                          window_started=now))
            else:
                if record.window_started <= cutoff:
                    record.failure_count, record.window_started, record.locked_until = 0, now, None
                record.failure_count += 1
                record.failure_limit = failure_limit
                if record.failure_count >= failure_limit:
                    record.locked_until = now + 900
            return
        reset_window = table.c.window_started <= cutoff
        count = case((reset_window, 1), else_=table.c.failure_count + 1)
        started = case((reset_window, now), else_=table.c.window_started)
        locked = case((reset_window, None), (table.c.failure_count + 1 >= failure_limit, now + 900), else_=table.c.locked_until)
        statement = insert(table).values(key_digest=key_digest, failure_count=1,
                                         failure_limit=failure_limit, window_started=now)
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.key_digest],
            set_={"failure_count": count, "failure_limit": failure_limit,
                  "window_started": started, "locked_until": locked},
        )
        session.execute(statement)


def reset_login_failures(key_digest: str) -> None:
    with get_session_factory().begin() as session:
        session.execute(delete(LoginThrottle).where(LoginThrottle.key_digest == key_digest))


class RegisterRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=160)
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=12, max_length=256)


class LoginRequest(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=1, max_length=256)
    mfa_code: str | None = Field(default=None, min_length=6, max_length=32)


bearer = HTTPBearer(auto_error=False)


def _secret() -> bytes:
    secret = os.getenv("AUTH_SECRET", "local-development-secret-change-before-deployment")
    if os.getenv("APP_ENV", "development").lower() in {"production", "prod"} and len(secret) < 32:
        raise RuntimeError("AUTH_SECRET must be at least 32 characters in production")
    return secret.encode()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(derived).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_part, hash_part = stored.split("$", 1)
        salt = base64.urlsafe_b64decode(salt_part)
        expected = base64.urlsafe_b64decode(hash_part)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def generate_mfa_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def totp_code(secret: str, timestamp: int | None = None) -> str:
    counter = (int(time.time()) if timestamp is None else timestamp) // 30
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0f
    binary = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{binary % 1_000_000:06d}"


def verify_totp(secret: str, code: str) -> bool:
    if not code.isdigit() or len(code) != 6:
        return False
    now = int(time.time())
    return any(hmac.compare_digest(totp_code(secret, timestamp), code)
               for timestamp in (now - 30, now, now + 30))


def hash_recovery_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().replace("-", "").encode()).hexdigest()


def create_access_token(user: User) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({
        "sub": user.id, "org": user.organization_id, "role": user.role,
        "ver": user.token_version,
        "exp": int(time.time()) + 3600,
    }, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(_secret(), payload.encode(), hashlib.sha256).digest()
    return f"{payload}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"


def decode_access_token(token: str) -> dict:
    try:
        payload, signature = token.split(".", 1)
        expected = hmac.new(_secret(), payload.encode(), hashlib.sha256).digest()
        supplied = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        if not hmac.compare_digest(expected, supplied):
            raise ValueError("Signature mismatch")
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if int(data["exp"]) <= int(time.time()):
            raise ValueError("Expired")
        return data
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired access token") from exc


def current_user(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    token = credentials.credentials if credentials else request.cookies.get("industrial_access")
    if token is None:
        raise HTTPException(status_code=401, detail="Authentication required", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None and request.method not in {"GET", "HEAD", "OPTIONS"}:
        csrf_cookie = request.cookies.get("industrial_csrf")
        csrf_header = request.headers.get("X-CSRF-Token")
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(status_code=403, detail="CSRF validation failed")
    claims = decode_access_token(token)
    with get_session_factory()() as session:
        if session.get(RevokedAccessToken, hashlib.sha256(token.encode()).hexdigest()):
            raise HTTPException(status_code=401, detail="Access token has been revoked")
        user = session.get(User, claims["sub"])
        if (user is None or not user.is_active or user.organization_id != claims["org"] or
                user.role != claims["role"] or claims.get("ver", 0) != user.token_version):
            raise HTTPException(status_code=401, detail="Invalid or revoked access token")
        session.expunge(user)
        return user


def require_role(*roles: str):
    def dependency(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient organization role")
        return user
    return dependency
