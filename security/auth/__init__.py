"""Authentication helpers for password and JWT-based sessions."""

from .passwords import hash_password, verify_password
from .revocation import (
    clear_revoked_tokens,
    is_token_revoked,
    revoke_token,
    revoke_token_id,
)
from .service import (
    AmbiguousUserError,
    DuplicateUserError,
    InvalidCredentialsError,
    PasswordPolicyError,
    authenticate_user,
    create_user,
    issue_token_pair,
    serialize_user,
)
from .tokens import (
    ACCESS_TOKEN_TYPE,
    REFRESH_TOKEN_TYPE,
    TokenError,
    TokenExpiredError,
    TokenInvalidError,
    TokenRevokedError,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_access_token_expiry_seconds,
    get_refresh_token_expiry_seconds,
)

__all__ = [
    "ACCESS_TOKEN_TYPE",
    "REFRESH_TOKEN_TYPE",
    "AmbiguousUserError",
    "DuplicateUserError",
    "InvalidCredentialsError",
    "PasswordPolicyError",
    "TokenError",
    "TokenExpiredError",
    "TokenInvalidError",
    "TokenRevokedError",
    "authenticate_user",
    "clear_revoked_tokens",
    "create_access_token",
    "create_refresh_token",
    "create_user",
    "decode_token",
    "get_access_token_expiry_seconds",
    "get_refresh_token_expiry_seconds",
    "hash_password",
    "is_token_revoked",
    "issue_token_pair",
    "revoke_token",
    "revoke_token_id",
    "serialize_user",
    "verify_password",
]
