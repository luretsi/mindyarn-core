"""Password hashing helpers."""

from __future__ import annotations

import bcrypt

BCRYPT_PASSWORD_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """Return a password hash for *password*."""
    password_bytes = password.encode("utf-8")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed_password: str | None) -> bool:
    """Return ``True`` when *password* matches *hashed_password*."""
    if not hashed_password:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False
    except TypeError:
        return False
