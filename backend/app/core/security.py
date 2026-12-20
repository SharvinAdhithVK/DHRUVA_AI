"""
Admin RBAC JWT helpers + opaque anonymous public session token utilities.
Public discovery uses opaque server-derived tokens (no bank login, no JWT in localStorage).
Admin actions use short-lived RBAC JWTs with iss, aud, jti, and role claims.
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt as _bcrypt
from jose import JWTError, jwt

from app.core.config import settings

ADMIN_ROLES = frozenset({"viewer", "operator", "reviewer", "release-admin"})

# In-memory JTI revocation set for single-process tests; backed by DB/Redis in production
_REVOKED_JTIS: set[str] = set()


def hash_password(plain: str) -> str:
    """Return a bcrypt hash of the plaintext password."""
    return _bcrypt.hashpw(plain.encode("utf-8"), _bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Return True if plaintext matches the stored bcrypt hash."""
    try:
        return _bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def generate_opaque_session_token() -> str:
    """Generate a cryptographically random opaque session token for public discovery."""
    return secrets.token_urlsafe(32)


def create_admin_token(
    subject: str,
    role: str,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a short-lived admin JWT with issuer, audience, jti, and role."""
    if role not in ADMIN_ROLES:
        raise ValueError(f"Unsupported admin role: {role}")
    now = datetime.now(tz=UTC)
    expire = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ADMIN_TOKEN_EXPIRE_MINUTES)
    )
    payload = {
        "sub": subject,
        "role": role,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "jti": secrets.token_hex(16),
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_admin_token(token: str) -> dict[str, Any] | None:
    """Verify admin JWT signature, issuer, audience, expiry, and revocation."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
        )
    except JWTError:
        return None
    jti = payload.get("jti")
    if not jti or jti in _REVOKED_JTIS:
        return None
    if payload.get("role") not in ADMIN_ROLES:
        return None
    return payload


def revoke_admin_jti(jti: str) -> None:
    """Revoke an admin token JTI."""
    _REVOKED_JTIS.add(jti)
