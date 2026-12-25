"""Cryptographic password hashing, device tokens, and JWT authentication."""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import secrets
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional, Tuple

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash a password or device secret with PBKDF2-HMAC-SHA256."""
    salt = salt or os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(plain: str, stored_hash: str) -> bool:
    if not stored_hash or not stored_hash.startswith("pbkdf2_sha256$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3:
        return False
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def generate_device_token() -> str:
    return secrets.token_urlsafe(32)


def create_access_token(
    subject: str,
    role: str,
    secret: str,
    algorithm: str = "HS256",
    expire_minutes: int = 720,
) -> str:
    now = datetime.now(timezone.utc)
    payload: Dict[str, Any] = {
        "sub": subject,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_access_token(token: str, secret: str, algorithm: str = "HS256") -> Dict[str, Any]:
    try:
        return jwt.decode(token, secret, algorithms=[algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication token expired"
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication token"
        ) from exc


class LoginAttemptThrottler:
    """Bounded per-key sliding-window rate limiter for failed login attempts."""

    def __init__(
        self,
        *,
        window_seconds: float = 60.0,
        max_failures: int = 5,
        max_keys: int = 4096,
    ):
        self.window_seconds = float(window_seconds)
        self.max_failures = int(max_failures)
        self.max_keys = int(max_keys)
        self._lock = threading.Lock()
        self._failures: OrderedDict[Tuple[str, str], Deque[float]] = OrderedDict()

    def _prune_key(self, key: Tuple[str, str], cutoff: float) -> Optional[Deque[float]]:
        dq = self._failures.get(key)
        if dq is None:
            return None
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if not dq:
            self._failures.pop(key, None)
            return None
        return dq

    def _prune_expired_all(self, cutoff: float) -> None:
        stale_keys = []
        for k, dq in self._failures.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(k)
        for k in stale_keys:
            self._failures.pop(k, None)
        while len(self._failures) > self.max_keys:
            self._failures.popitem(last=False)

    def check_allowed(self, key: Tuple[str, str]) -> Tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._prune_key(key, cutoff)
            if dq is not None and len(dq) >= self.max_failures:
                retry_after = max(1, int(math.ceil(dq[0] + self.window_seconds - now)))
                self._failures.move_to_end(key)
                return False, retry_after
            return True, 0

    def record_failure(self, key: Tuple[str, str]) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if len(self._failures) >= self.max_keys:
                self._prune_expired_all(cutoff)
            dq = self._prune_key(key, cutoff)
            if dq is None:
                dq = deque()
                self._failures[key] = dq
            dq.append(now)
            self._failures.move_to_end(key)
            while len(self._failures) > self.max_keys:
                self._failures.popitem(last=False)

    def reset(self, key: Tuple[str, str]) -> None:
        with self._lock:
            self._failures.pop(key, None)


def extract_bearer_token(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> str:
    if credentials and credentials.credentials:
        return credentials.credentials
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing authentication token",
    )


def require_device_headers(
    x_device_id: Optional[str] = Header(default=None, alias="X-Device-ID"),
    x_device_token: Optional[str] = Header(default=None, alias="X-Device-Token"),
) -> tuple[str, str]:
    if not x_device_id or not x_device_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing device authentication headers",
        )
    return x_device_id.strip(), x_device_token.strip()
