"""
Authentication and authorization module for the WasteDash FastAPI backend.

- Reuses `db.verify_password` directly for PBKDF2-HMAC-SHA256 credential verification.
- Requires `API_AUTH_SECRET` from environment / `.env` (no silent predictable or temporary fallback).
- Signs and verifies time-limited Bearer tokens via `itsdangerous.URLSafeTimedSerializer`.
- Always resolves live user identity and role from MongoDB `users` (never trusts client-supplied IDs).
"""

import os
from typing import Any, Dict

from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from db import verify_password as db_verify_password
from api import database

load_dotenv()

TOKEN_SALT = "wastedash-fastapi-auth-v1"
DEFAULT_TOKEN_TTL_SECONDS = 8 * 60 * 60  # 8 hours
MIN_SECRET_LENGTH = 16

_bearer_scheme = HTTPBearer(auto_error=False)


def _get_auth_secret() -> str:
    """
    Require `API_AUTH_SECRET` from environment.
    Raises RuntimeError if missing or weak — never uses a predictable/temporary fallback.
    """
    load_dotenv()
    secret = (os.getenv("API_AUTH_SECRET") or "").strip()
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            f"API_AUTH_SECRET environment variable must be set and at least {MIN_SECRET_LENGTH} characters long."
        )
    return secret


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_get_auth_secret(), salt=TOKEN_SALT)


def get_token_ttl_seconds() -> int:
    raw = (os.getenv("API_TOKEN_TTL_SECONDS") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return DEFAULT_TOKEN_TTL_SECONDS


def create_access_token(user_id: int, role: str) -> str:
    serializer = _get_serializer()
    return serializer.dumps({"uid": int(user_id), "role": str(role)})


def decode_access_token(token: str, max_age: int = None) -> Dict[str, Any]:
    serializer = _get_serializer()
    ttl = get_token_ttl_seconds() if max_age is None else int(max_age)
    try:
        payload = serializer.loads(token, max_age=ttl)
    except SignatureExpired as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except BadSignature as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if not isinstance(payload, dict) or "uid" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def authenticate_user(contact: str, password: str) -> Dict[str, Any]:
    """
    Verify user credentials against MongoDB `users` using `db.verify_password`.
    Supports login by email (`contact`) or phone number (`phone`).
    """
    if not contact or not password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/phone or password.",
        )

    db = database.get_db()
    target_lower = contact.strip().lower()
    target_raw = contact.strip()
    user = db.users.find_one({"$or": [{"contact": target_lower}, {"phone": target_raw}]})
    if not user and "@wastedash.in" in target_lower:
        user = db.users.find_one({"contact": target_lower.replace("@wastedash.in", "@ecogo.in")})
    elif not user and "@ecogo.in" in target_lower:
        user = db.users.find_one({"contact": target_lower.replace("@ecogo.in", "@wastedash.in")})

    if not user or not db_verify_password(password, user.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/phone or password.",
        )

    return dict(user)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer_scheme),
) -> Dict[str, Any]:
    """
    FastAPI dependency: validates Bearer token and loads live user record from MongoDB.
    """
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_access_token(credentials.credentials)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    uid = payload["uid"]
    db = database.get_db()
    user = db.users.find_one({"id": int(uid)})
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return dict(user)


def require_collector(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """FastAPI dependency enforcing authenticated `collector` role."""
    if current_user.get("role") != "collector":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Collector role required for this action.",
        )
    return current_user
