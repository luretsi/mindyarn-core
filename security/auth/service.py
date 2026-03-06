"""Database-backed authentication services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mindyarn.db import User
from .passwords import BCRYPT_PASSWORD_MAX_BYTES, hash_password, verify_password
from .tokens import (
    create_access_token,
    create_refresh_token,
    get_access_token_expiry_seconds,
    get_refresh_token_expiry_seconds,
)


class PasswordPolicyError(ValueError):
    """Raised when a password does not meet policy requirements."""


class DuplicateUserError(ValueError):
    """Raised when a user already exists."""


class InvalidCredentialsError(ValueError):
    """Raised when login credentials are invalid."""


class AmbiguousUserError(ValueError):
    """Raised when an email matches multiple customer workspaces."""


@dataclass(slots=True)
class IssuedTokenPair:
    """Access and refresh tokens issued for a user."""

    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _roles_for_user(user: User) -> list[str]:
    typed_user = cast(Any, user)
    return ["admin", "user"] if typed_user.is_admin else ["user"]


def _normalize_customer_id(customer_id: str | None) -> str:
    value = (customer_id or "").strip().lower()
    if value:
        return value.replace(" ", "-")
    return f"cust-{uuid.uuid4().hex[:12]}"


def _validate_password(password: str) -> None:
    if len(password) < 8:
        raise PasswordPolicyError("Password must be at least 8 characters long")
    if len(password.encode("utf-8")) > BCRYPT_PASSWORD_MAX_BYTES:
        raise PasswordPolicyError(
            f"Password must be at most {BCRYPT_PASSWORD_MAX_BYTES} bytes when UTF-8 encoded"
        )


def serialize_user(user: User) -> dict[str, object]:
    """Serialize a database user for API responses."""
    typed_user = cast(Any, user)
    return {
        "id": typed_user.id,
        "email": typed_user.email,
        "display_name": typed_user.display_name,
        "customer_id": typed_user.customer_id,
        "is_active": typed_user.is_active,
        "is_admin": typed_user.is_admin,
        "roles": _roles_for_user(user),
    }


def issue_token_pair(user: User) -> IssuedTokenPair:
    """Issue a new access/refresh token pair for *user*."""
    roles = _roles_for_user(user)
    typed_user = cast(Any, user)
    return IssuedTokenPair(
        access_token=create_access_token(
            subject=str(typed_user.id),
            customer_id=str(typed_user.customer_id),
            roles=roles,
        ),
        refresh_token=create_refresh_token(
            subject=str(typed_user.id),
            customer_id=str(typed_user.customer_id),
            roles=roles,
        ),
        expires_in=get_access_token_expiry_seconds(),
        refresh_expires_in=get_refresh_token_expiry_seconds(),
    )


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
    customer_id: str | None = None,
) -> User:
    """Create and persist a new user account."""
    _validate_password(password)

    normalized_email = _normalize_email(email)
    normalized_customer_id = _normalize_customer_id(customer_id)
    user_model = cast(Any, User)

    existing_stmt = select(User).where(
        user_model.customer_id == normalized_customer_id,
        user_model.email == normalized_email,
    )
    existing = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        raise DuplicateUserError("A user with that email already exists in this workspace")

    existing_customer_stmt = (
        select(user_model.id).where(user_model.customer_id == normalized_customer_id).limit(1)
    )
    is_first_user = (await session.execute(existing_customer_stmt)).scalar_one_or_none() is None

    user = User(
        email=normalized_email,
        display_name=(display_name or "").strip() or None,
        customer_id=normalized_customer_id,
        hashed_password=hash_password(password),
        is_active=True,
        is_admin=is_first_user,
    )
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


async def authenticate_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    customer_id: str | None = None,
) -> User:
    """Validate credentials and return the matching user."""
    normalized_email = _normalize_email(email)
    user_model = cast(Any, User)

    stmt = select(User).where(user_model.email == normalized_email, user_model.is_active.is_(True))
    if customer_id:
        stmt = stmt.where(user_model.customer_id == _normalize_customer_id(customer_id))

    users = list((await session.execute(stmt)).scalars().all())
    if not users:
        raise InvalidCredentialsError("Invalid email or password")

    if len(users) > 1:
        raise AmbiguousUserError("Multiple workspaces matched this email. Provide a customer ID.")

    user = users[0]
    if not verify_password(password, str(cast(Any, user).hashed_password)):
        raise InvalidCredentialsError("Invalid email or password")

    return user
