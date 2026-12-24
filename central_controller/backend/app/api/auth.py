"""Administrator authentication and server clock synchronization endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.api.deps import get_container, get_current_admin
from app.core.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


class AuthCredentials(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str


@router.get("/auth/status")
def auth_status(request: Request):
    container = get_container(request)
    with container.db_manager.session() as db:
        user_count = container.user_repo.count(db)
    return {"setup_required": user_count == 0}


@router.post("/auth/setup", response_model=TokenResponse)
def setup_initial_admin(payload: AuthCredentials, request: Request):
    container = get_container(request)
    with container.db_manager.session() as db:
        if container.user_repo.count(db) > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Administrator account already exists. Please sign in.",
            )
        container.user_repo.create(
            db,
            username=payload.username.strip(),
            password_hash=hash_password(payload.password),
            role="admin",
        )
    container.audit_service.log(
        actor=payload.username.strip(),
        action="admin_setup",
        target_type="user",
        target_id=payload.username.strip(),
        ip_address=request.client.host if request.client else None,
    )
    token = create_access_token(
        subject=payload.username.strip(),
        role="admin",
        secret=container.settings.jwt_secret,
        algorithm=container.settings.jwt_algorithm,
        expire_minutes=container.settings.jwt_expire_minutes,
    )
    return TokenResponse(access_token=token, username=payload.username.strip())


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: AuthCredentials, request: Request):
    container = get_container(request)
    with container.db_manager.session() as db:
        user = container.user_repo.get_by_username(db, payload.username.strip())
        if not user or not verify_password(payload.password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
            )
    container.audit_service.log(
        actor=user.username,
        action="admin_login",
        target_type="user",
        target_id=user.username,
        ip_address=request.client.host if request.client else None,
    )
    token = create_access_token(
        subject=user.username,
        role=user.role,
        secret=container.settings.jwt_secret,
        algorithm=container.settings.jwt_algorithm,
        expire_minutes=container.settings.jwt_expire_minutes,
    )
    return TokenResponse(access_token=token, username=user.username)


@router.get("/auth/me")
def me(admin: str = Depends(get_current_admin)):
    return {"username": admin, "role": "admin"}


def _format_utc_offset_name(offset_seconds: int) -> str:
    if offset_seconds == 0:
        return "UTC"
    sign = "+" if offset_seconds >= 0 else "-"
    hours, rem = divmod(abs(offset_seconds), 3600)
    minutes = rem // 60
    return f"UTC{sign}{hours:02d}:{minutes:02d}"


@router.get("/time")
def server_time():
    """Authoritative timestamp and controller local timezone endpoint for receiver clock calibration."""
    local_now = datetime.now().astimezone()
    offset = local_now.utcoffset()
    offset_seconds = int(round(offset.total_seconds())) if offset is not None else 0
    return {
        "utc_iso": local_now.astimezone(timezone.utc).isoformat(),
        "local_iso": local_now.isoformat(),
        "epoch_seconds": local_now.timestamp(),
        "utc_offset_seconds": offset_seconds,
        "timezone_name": _format_utc_offset_name(offset_seconds),
    }
