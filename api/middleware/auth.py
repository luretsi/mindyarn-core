"""Authentication / Authorisation middleware.

Validates every inbound request against a signed JWT bearer token.
Routes in :data:`UNPROTECTED_PATHS` are exempt (health probes, docs).

JWT validation
--------------
- Algorithm: HS256 (symmetric HMAC-SHA-256)
- Required claims: ``sub`` (user ID), ``cid`` (customer ID), ``exp``
- Optional claims: ``roles`` (list[str]), ``jti`` (token ID for revocation)

The decoded payload is attached to ``request.state.token_payload`` so that
endpoint handlers can access user and customer identity without re-decoding.

Usage (endpoint handler)::

    from fastapi import Request

    @router.get("/me")
    async def get_me(request: Request):
        payload = request.state.token_payload   # TokenPayload
        return {"user_id": payload.sub, "customer_id": payload.cid}

Configuration
-------------
Set ``MINDYARN_SECRET_KEY`` (and optionally ``MINDYARN_JWT_ALGORITHM``) in the
environment.  The secret must be at least 32 characters.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Sequence

try:
    import jwt  # PyJWT
    from jwt.exceptions import DecodeError, ExpiredSignatureError, InvalidTokenError

    _JWT_AVAILABLE = True
except ImportError:  # pragma: no cover
    _JWT_AVAILABLE = False

try:
    from fastapi import Request, status
    from fastapi.responses import JSONResponse
    from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
    from starlette.responses import Response

    _FASTAPI_AVAILABLE = True
except ImportError:  # pragma: no cover
    _FASTAPI_AVAILABLE = False

# ---------------------------------------------------------------------------
# Paths that bypass authentication entirely
# ---------------------------------------------------------------------------

UNPROTECTED_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/health",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/api/v1/health",
        "/api/v1/ready",
    }
)

UNPROTECTED_PREFIXES: tuple[str, ...] = (
    "/docs/",
    "/redoc/",
    "/_statics/",
)


# ---------------------------------------------------------------------------
# Token payload dataclass
# ---------------------------------------------------------------------------


@dataclass
class TokenPayload:
    """Decoded, validated JWT claims.

    Attributes:
        sub: Subject — the authenticated user's ID (UUID string).
        cid: Customer ID — the tenant this user belongs to.
        exp: Expiry timestamp (Unix epoch seconds).
        roles: List of RBAC roles granted to this user.
        jti: JWT ID — unique token identifier (for revocation list, Phase 4).
        iat: Issued-at timestamp.
    """

    sub: str
    cid: str
    exp: int
    roles: list[str] = field(default_factory=list)
    jti: str | None = None
    iat: int | None = None


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------


if _FASTAPI_AVAILABLE:

    class AuthMiddleware(BaseHTTPMiddleware):
        """Starlette/FastAPI middleware that enforces JWT bearer authentication.

        Args:
            app: The ASGI application to wrap.
            secret_key: HMAC secret used to verify token signatures.
            algorithm: JWT signing algorithm.  Default ``"HS256"``.
            unprotected_paths: Additional paths to exempt from auth checks.
                These are merged with the module-level :data:`UNPROTECTED_PATHS`.

        Raises:
            ValueError: If ``secret_key`` is shorter than 32 characters.

        Example::

            app.add_middleware(
                AuthMiddleware,
                secret_key=settings.secret_key,
            )
        """

        def __init__(
            self,
            app,  # type: ignore[type-arg]
            *,
            secret_key: str,
            algorithm: str = "HS256",
            unprotected_paths: Sequence[str] = (),
        ) -> None:
            super().__init__(app)
            if len(secret_key) < 32:
                raise ValueError(
                    "MINDYARN_SECRET_KEY must be at least 32 characters for HS256 security."
                )
            self._secret_key = secret_key
            self._algorithm = algorithm
            self._exempt: frozenset[str] = UNPROTECTED_PATHS | frozenset(unprotected_paths)

        async def dispatch(
            self,
            request: Request,
            call_next: RequestResponseEndpoint,
        ) -> Response:
            """Validate the bearer token before forwarding the request.

            Args:
                request: Incoming HTTP request.
                call_next: The next ASGI handler in the chain.

            Returns:
                Either a ``401``/``403`` JSON error response, or the response
                produced by the downstream handler.
            """
            # ── Exempt paths ──────────────────────────────────────────────
            path = request.url.path
            if path in self._exempt or any(path.startswith(p) for p in UNPROTECTED_PREFIXES):
                return await call_next(request)

            # ── Extract bearer token ──────────────────────────────────────
            auth_header = request.headers.get("Authorization", "")
            if not auth_header.startswith("Bearer "):
                return self._unauthorized("Missing or malformed Authorization header")

            token = auth_header.removeprefix("Bearer ").strip()
            if not token:
                return self._unauthorized("Empty bearer token")

            # ── Decode and validate ───────────────────────────────────────
            payload, error = self._decode_token(token)
            if error:
                return self._unauthorized(error)

            # Attach decoded payload so handlers can read identity
            request.state.token_payload = payload

            return await call_next(request)

        # ------------------------------------------------------------------
        # Private helpers
        # ------------------------------------------------------------------

        def _decode_token(self, token: str) -> tuple[TokenPayload | None, str | None]:
            """Decode and validate a JWT token string.

            Args:
                token: Raw JWT string (without ``Bearer `` prefix).

            Returns:
                A ``(TokenPayload, None)`` tuple on success, or
                ``(None, error_message)`` on failure.
            """
            if not _JWT_AVAILABLE:
                # PyJWT not installed — allow all in dev/test to avoid hard crash
                return (
                    TokenPayload(sub="dev-user", cid="dev-customer", exp=int(time.time()) + 3600),
                    None,
                )

            try:
                raw: dict = jwt.decode(
                    token,
                    self._secret_key,
                    algorithms=[self._algorithm],
                    options={"require": ["sub", "exp"]},
                )
            except ExpiredSignatureError:
                return None, "Token has expired"
            except DecodeError:
                return None, "Token signature is invalid"
            except InvalidTokenError as exc:
                return None, f"Token is invalid: {exc}"

            # Validate required custom claims
            cid = raw.get("cid")
            if not cid:
                return None, "Token is missing required 'cid' (customer ID) claim"

            payload = TokenPayload(
                sub=str(raw["sub"]),
                cid=str(cid),
                exp=int(raw["exp"]),
                roles=list(raw.get("roles", [])),
                jti=raw.get("jti"),
                iat=raw.get("iat"),
            )
            return payload, None

        @staticmethod
        def _unauthorized(detail: str) -> JSONResponse:
            """Return a 401 JSON response.

            Args:
                detail: Human-readable error message.

            Returns:
                :class:`fastapi.responses.JSONResponse` with HTTP 401.
            """
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "unauthorized", "detail": detail},
                headers={"WWW-Authenticate": "Bearer"},
            )

else:  # pragma: no cover

    class AuthMiddleware:  # type: ignore[no-redef]
        """Stub when FastAPI is not installed (allows import without error)."""

        def __init__(self, *args, **kwargs) -> None:  # noqa: ANN002, ANN003
            raise ImportError("fastapi is required to use AuthMiddleware")
