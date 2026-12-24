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


@router.get("/time")
def server_time():
    """Authoritative UTC timestamp endpoint for receiver clock offset calibration."""
    now = datetime.now(timezone.utc)
    return {"utc_iso": now.isoformat(), "epoch_seconds": now.timestamp()}
