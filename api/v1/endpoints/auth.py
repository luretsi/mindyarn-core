"""Authentication endpoints for registration, login, refresh, and logout."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import TokenPayload
from api.v1.dependencies import get_current_user, get_db_session
from mindyarn.db import User
from security.auth import (
    AmbiguousUserError,
    DuplicateUserError,
    InvalidCredentialsError,
    PasswordPolicyError,
    REFRESH_TOKEN_TYPE,
    TokenError,
    authenticate_user,
    create_user,
    decode_token,
    issue_token_pair,
    revoke_token,
    serialize_user,
)

logger = logging.getLogger(__name__)
router = APIRouter()

DbSession = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUser = Annotated[TokenPayload, Depends(get_current_user)]


class UserResponse(BaseModel):
    """Authenticated user information returned by auth endpoints."""

    id: str
    email: str
    display_name: str | None = None
    customer_id: str
    is_active: bool
    is_admin: bool
    roles: list[str] = Field(default_factory=list)


class AuthTokensResponse(BaseModel):
    """Response payload for successful auth flows."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_expires_in: int
    user: UserResponse


class RegisterRequest(BaseModel):
    """Registration request body."""

    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=8, max_length=256)
    display_name: str | None = Field(default=None, max_length=255)
    customer_id: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    """Login request body."""

    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=1, max_length=256)
    customer_id: str | None = Field(default=None, max_length=64)


class RefreshRequest(BaseModel):
    """Refresh request body."""

    refresh_token: str = Field(..., min_length=1)


class LogoutRequest(BaseModel):
    """Logout request body."""

    refresh_token: str | None = None


class LogoutResponse(BaseModel):
    """Logout response."""

    revoked: int


def _build_auth_response(user: User) -> AuthTokensResponse:
    token_pair = issue_token_pair(user)
    return AuthTokensResponse(
        access_token=token_pair.access_token,
        refresh_token=token_pair.refresh_token,
        expires_in=token_pair.expires_in,
        refresh_expires_in=token_pair.refresh_expires_in,
        user=UserResponse.model_validate(serialize_user(user)),
    )


async def _get_user_by_identity(session: AsyncSession, claims: dict[str, Any]) -> User | None:
    stmt = select(User).where(
        User.id == str(claims["sub"]),
        User.customer_id == str(claims["cid"]),
        User.is_active.is_(True),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


@router.post(
    "/register",
    response_model=AuthTokensResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account",
)
async def register(body: RegisterRequest, session: DbSession) -> AuthTokensResponse:
    """Register a new user and issue an initial token pair."""
    try:
        user = await create_user(
            session,
            email=body.email,
            password=body.password,
            display_name=body.display_name,
            customer_id=body.customer_id,
        )
    except PasswordPolicyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except DuplicateUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    logger.info("auth.registered user_id=%s customer_id=%s", user.id, user.customer_id)
    return _build_auth_response(user)


@router.post(
    "/login",
    response_model=AuthTokensResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate with email and password",
)
async def login(body: LoginRequest, session: DbSession) -> AuthTokensResponse:
    """Authenticate a user and issue a fresh token pair."""
    try:
        user = await authenticate_user(
            session,
            email=body.email,
            password=body.password,
            customer_id=body.customer_id,
        )
    except AmbiguousUserError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except InvalidCredentialsError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    logger.info("auth.logged_in user_id=%s customer_id=%s", user.id, user.customer_id)
    return _build_auth_response(user)


@router.post(
    "/refresh",
    response_model=AuthTokensResponse,
    status_code=status.HTTP_200_OK,
    summary="Refresh an access token",
)
async def refresh(body: RefreshRequest, session: DbSession) -> AuthTokensResponse:
    """Rotate a refresh token and return a fresh token pair."""
    try:
        claims = decode_token(body.refresh_token, expected_type=REFRESH_TOKEN_TYPE)
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    user = await _get_user_by_identity(session, claims)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The refresh token no longer maps to an active user",
        )

    revoke_token(claims)
    logger.info("auth.refreshed user_id=%s customer_id=%s", user.id, user.customer_id)
    return _build_auth_response(user)


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
    summary="Revoke the current session",
)
async def logout(body: LogoutRequest, request: Request) -> LogoutResponse:
    """Revoke the current access token and optional refresh token."""
    revoked = 0
    access_claims = getattr(request.state, "token_claims", None)
    if isinstance(access_claims, dict):
        revoke_token(access_claims)
        revoked += 1

    if body.refresh_token:
        try:
            refresh_claims = decode_token(body.refresh_token, expected_type=REFRESH_TOKEN_TYPE)
        except TokenError:
            refresh_claims = None
        if refresh_claims is not None:
            revoke_token(refresh_claims)
            revoked += 1

    return LogoutResponse(revoked=revoked)


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Return the authenticated user",
)
async def me(user: CurrentUser, session: DbSession) -> UserResponse:
    """Return the current authenticated user record."""
    stmt = select(User).where(
        User.id == user.sub,
        User.customer_id == user.cid,
    )
    db_user = (await session.execute(stmt)).scalar_one_or_none()
    if db_user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Authenticated user does not exist in the local auth store",
        )

    return UserResponse.model_validate(serialize_user(db_user))
