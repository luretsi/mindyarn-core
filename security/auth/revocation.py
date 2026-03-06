"""In-memory JWT revocation registry."""

from __future__ import annotations

import time
from threading import Lock

_revoked_tokens: dict[str, int] = {}
_revocation_lock = Lock()


def _prune(now: int | None = None) -> None:
    current = now or int(time.time())
    expired = [token_id for token_id, expires_at in _revoked_tokens.items() if expires_at <= current]
    for token_id in expired:
        _revoked_tokens.pop(token_id, None)


def revoke_token_id(token_id: str | None, expires_at: int | None) -> None:
    """Revoke a token identifier until *expires_at*."""
    if not token_id:
        return

    ttl = expires_at or int(time.time()) + 3600
    with _revocation_lock:
        _prune()
        _revoked_tokens[token_id] = ttl


def revoke_token(claims: dict[str, object]) -> None:
    """Revoke the JWT claims payload if it contains a ``jti``."""
    token_id = claims.get("jti")
    expires_at = claims.get("exp")
    revoke_token_id(
        str(token_id) if token_id is not None else None,
        int(expires_at) if expires_at is not None else None,
    )


def is_token_revoked(token_id: str | None) -> bool:
    """Return ``True`` when *token_id* has been revoked."""
    if not token_id:
        return False

    with _revocation_lock:
        _prune()
        return token_id in _revoked_tokens


def clear_revoked_tokens() -> None:
    """Clear the in-memory revocation registry."""
    with _revocation_lock:
        _revoked_tokens.clear()
