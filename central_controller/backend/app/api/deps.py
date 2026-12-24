"""Shared FastAPI dependencies for accessing services and enforcing authentication."""

from __future__ import annotations

from typing import Tuple

from fastapi import Depends, HTTPException, Request, status

from app.core.security import (
    decode_access_token,
    extract_bearer_token,
    require_device_headers,
)


def get_container(request: Request):
    return request.app.state.container


def get_current_admin(
    request: Request,
    token: str = Depends(extract_bearer_token),
) -> str:
    container = get_container(request)
    claims = decode_access_token(
        token,
        secret=container.settings.jwt_secret,
        algorithm=container.settings.jwt_algorithm,
    )
    username = claims.get("sub")
    if not username:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")
    with container.db_manager.session() as db:
        user = container.user_repo.get_by_username(db, username)
        if not user or not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Inactive or unknown user")
    return username


def get_authenticated_device(
    request: Request,
    headers: Tuple[str, str] = Depends(require_device_headers),
) -> str:
    device_id, device_token = headers
    container = get_container(request)
    if not container.device_manager.verify_device_token(device_id, device_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid device credentials",
        )
    return device_id
