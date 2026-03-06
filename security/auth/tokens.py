"""JWT creation and validation helpers."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any, cast

import jwt
from jwt.exceptions import DecodeError, ExpiredSignatureError, InvalidTokenError
from config.settings import get_settings
from .revocation import is_token_revoked


ACCESS_TOKEN_TYPE = "access"
REFRESH_TOKEN_TYPE = "refresh"


class TokenError(ValueError):
    """Base token error."""


class TokenExpiredError(TokenError):
    """Raised when a token has expired."""


class TokenInvalidError(TokenError):
    """Raised when a token is malformed or invalid."""


class TokenRevokedError(TokenError):
    """Raised when a token has been revoked."""

def _algorithm() -> str:
    return os.getenv("JWT_ALGORITHM") or os.getenv("MINDYARN_JWT_ALGORITHM") or "HS256"


def get_access_token_expiry_seconds() -> int:
    raw = os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES") or os.getenv(
        "MINDYARN_JWT_ACCESS_TOKEN_EXPIRE_MINUTES"
    )
    minutes = int(raw) if raw else 30
    return max(60, minutes * 60)


def get_refresh_token_expiry_seconds() -> int:
    raw = os.getenv("JWT_REFRESH_TOKEN_EXPIRE_DAYS") or os.getenv(
        "MINDYARN_JWT_REFRESH_TOKEN_EXPIRE_DAYS"
    )
    days = int(raw) if raw else 30
    return max(1, days) * 24 * 60 * 60


def _build_claims(
    *,
    subject: str,
    customer_id: str,
    roles: list[str],
    token_type: str,
    expires_in: int,
) -> dict[str, Any]:
    now = int(time.time())
    return {
        "sub": subject,
        "cid": customer_id,
        "roles": roles,
        "iat": now,
        "exp": now + expires_in,
        "jti": str(uuid.uuid4()),
        "type": token_type,
    }


def create_access_token(*, subject: str, customer_id: str, roles: list[str]) -> str:
    """Create a signed access token."""
    settings = cast(Any, get_settings())
    claims = _build_claims(
        subject=subject,
        customer_id=customer_id,
        roles=roles,
        token_type=ACCESS_TOKEN_TYPE,
        expires_in=get_access_token_expiry_seconds(),
    )
    return jwt.encode(claims, settings.secret_key, algorithm=_algorithm())


def create_refresh_token(*, subject: str, customer_id: str, roles: list[str]) -> str:
    """Create a signed refresh token."""
    settings = cast(Any, get_settings())
    claims = _build_claims(
        subject=subject,
        customer_id=customer_id,
        roles=roles,
        token_type=REFRESH_TOKEN_TYPE,
        expires_in=get_refresh_token_expiry_seconds(),
    )
    return jwt.encode(claims, settings.secret_key, algorithm=_algorithm())


def decode_token(
    token: str,
    *,
    expected_type: str | None = None,
    secret_key: str | None = None,
    algorithm: str | None = None,
) -> dict[str, Any]:
    """Decode a signed JWT and validate its required claims."""
    settings = cast(Any, get_settings())

    try:
        claims = jwt.decode(
            token,
            secret_key or settings.secret_key,
            algorithms=[algorithm or _algorithm()],
            options={"require": ["sub", "cid", "exp"]},
        )
    except ExpiredSignatureError as exc:
        raise TokenExpiredError("Token has expired") from exc
    except DecodeError as exc:
        raise TokenInvalidError("Token signature is invalid") from exc
    except InvalidTokenError as exc:
        raise TokenInvalidError(f"Token is invalid: {exc}") from exc

    cid = claims.get("cid")
    if not cid:
        raise TokenInvalidError("Token is missing required 'cid' (customer ID) claim")

    token_id = claims.get("jti")
    if token_id is not None and is_token_revoked(str(token_id)):
        raise TokenRevokedError("Token has been revoked")

    token_type = claims.get("type")
    if expected_type == REFRESH_TOKEN_TYPE and token_type != REFRESH_TOKEN_TYPE:
        raise TokenInvalidError("Refresh token is required")

    if expected_type == ACCESS_TOKEN_TYPE and token_type not in (None, ACCESS_TOKEN_TYPE):
        raise TokenInvalidError("Access token is required")

    return claims
