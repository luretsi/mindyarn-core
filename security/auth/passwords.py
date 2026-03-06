"""Password hashing helpers."""

from __future__ import annotations

from passlib.context import CryptContext

_PASSWORD_CONTEXT = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Return a bcrypt hash for *password*."""
    return _PASSWORD_CONTEXT.hash(password)


def verify_password(password: str, hashed_password: str | None) -> bool:
    """Return ``True`` when *password* matches *hashed_password*."""
    if not hashed_password:
        return False
    return _PASSWORD_CONTEXT.verify(password, hashed_password)
