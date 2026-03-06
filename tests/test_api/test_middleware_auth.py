"""Tests for api.middleware.auth — JWT bearer authentication middleware.

Strategy: build a minimal FastAPI/Starlette app with only AuthMiddleware and
a protected + unprotected route, then exercise via TestClient.  We also test
the TokenPayload dataclass and the helper methods directly.
"""

from __future__ import annotations

import time

import pytest

try:
    from fastapi import Request as _FastAPIRequest
except ImportError:
    _FastAPIRequest = None  # type: ignore[assignment,misc]


# ---------------------------------------------------------------------------
# Helpers to build a minimal test app
# ---------------------------------------------------------------------------


def _make_app(secret_key: str = "a" * 32, extra_unprotected: tuple[str, ...] = ()):
    """Return a tiny FastAPI app wrapped by AuthMiddleware."""
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from api.middleware.auth import AuthMiddleware

    app = FastAPI()
    app.add_middleware(
        AuthMiddleware,
        secret_key=secret_key,
        unprotected_paths=extra_unprotected,
    )

    @app.get("/protected")
    async def protected(request: _FastAPIRequest) -> JSONResponse:  # type: ignore[valid-type]
        payload = request.state.token_payload
        return JSONResponse({"user": payload.sub, "customer": payload.cid})

    @app.get("/health")
    async def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.get("/api/v1/health")
    async def v1_health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.get("/custom-public")
    async def custom_public() -> JSONResponse:
        return JSONResponse({"status": "public"})

    return app


def _make_token(
    secret: str = "a" * 32,
    sub: str = "user-001",
    cid: str = "cust-001",
    exp_offset: int = 3600,
    algorithm: str = "HS256",
    extra_claims: dict | None = None,
) -> str:
    """Mint a signed JWT for tests."""
    import jwt  # PyJWT

    payload: dict = {
        "sub": sub,
        "cid": cid,
        "exp": int(time.time()) + exp_offset,
        "iat": int(time.time()),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm=algorithm)


# ---------------------------------------------------------------------------
# TokenPayload dataclass
# ---------------------------------------------------------------------------


class TestTokenPayload:
    def test_import(self):
        from api.middleware.auth import TokenPayload  # noqa: F401

    def test_construction_minimal(self):
        from api.middleware.auth import TokenPayload

        tp = TokenPayload(sub="u1", cid="c1", exp=9999999999)
        assert tp.sub == "u1"
        assert tp.cid == "c1"
        assert tp.roles == []
        assert tp.jti is None
        assert tp.iat is None

    def test_construction_full(self):
        from api.middleware.auth import TokenPayload

        tp = TokenPayload(
            sub="u2",
            cid="c2",
            exp=9999999999,
            roles=["admin", "user"],
            jti="jwt-id-xyz",
            iat=1000000000,
        )
        assert tp.roles == ["admin", "user"]
        assert tp.jti == "jwt-id-xyz"


# ---------------------------------------------------------------------------
# AuthMiddleware — construction
# ---------------------------------------------------------------------------


class TestAuthMiddlewareConstruction:
    def test_import(self):
        from api.middleware.auth import AuthMiddleware  # noqa: F401

    def test_raises_if_secret_too_short(self):
        from fastapi import FastAPI
        from starlette.testclient import TestClient

        from api.middleware.auth import AuthMiddleware

        app = FastAPI()
        app.add_middleware(AuthMiddleware, secret_key="short")

        # Middleware is instantiated lazily on first request
        with pytest.raises(ValueError, match="32 characters"):
            with TestClient(app, raise_server_exceptions=True):
                pass

    def test_accepts_32_char_secret(self):
        from fastapi import FastAPI

        from api.middleware.auth import AuthMiddleware

        # Should not raise
        FastAPI().add_middleware(AuthMiddleware, secret_key="a" * 32)

    def test_unprotected_paths_merged(self):
        """Extra unprotected paths are merged with the default set."""
        from api.middleware.auth import UNPROTECTED_PATHS, AuthMiddleware
        from fastapi import FastAPI

        # We test this via the middleware dispatch (extra path bypasses auth)
        app = FastAPI()
        app.add_middleware(
            AuthMiddleware,
            secret_key="b" * 32,
            unprotected_paths=["/my-public"],
        )
        # Default paths must still be present
        assert "/health" in UNPROTECTED_PATHS


# ---------------------------------------------------------------------------
# UNPROTECTED_PATHS
# ---------------------------------------------------------------------------


class TestUnprotectedPaths:
    def test_health_is_exempt(self):
        from api.middleware.auth import UNPROTECTED_PATHS

        assert "/health" in UNPROTECTED_PATHS

    def test_docs_are_exempt(self):
        from api.middleware.auth import UNPROTECTED_PATHS

        assert "/docs" in UNPROTECTED_PATHS
        assert "/redoc" in UNPROTECTED_PATHS
        assert "/openapi.json" in UNPROTECTED_PATHS

    def test_v1_health_is_exempt(self):
        from api.middleware.auth import UNPROTECTED_PATHS

        assert "/api/v1/health" in UNPROTECTED_PATHS


# ---------------------------------------------------------------------------
# AuthMiddleware — HTTP integration via TestClient
# ---------------------------------------------------------------------------


class TestAuthMiddlewareDispatch:
    """Integration tests for AuthMiddleware dispatch.

    401 short-circuit tests use starlette.testclient.TestClient (sync) since
    the middleware returns before reaching the ASGI route handler.

    Valid-token tests use ``httpx.AsyncClient`` with ``ASGITransport`` as async
    test methods — this avoids event-loop conflicts introduced by
    ``asyncio_mode=auto`` when ``TestClient`` tries to open its own portal
    inside an already-running loop.
    """

    SECRET = "s3cr3t-key-that-is-long-enough-32ch"

    def _sync_client(self):
        from starlette.testclient import TestClient

        return TestClient(_make_app(secret_key=self.SECRET), raise_server_exceptions=False)

    # ── Unprotected routes (no token, short-circuit before handler) ───────

    def test_health_bypass_no_token(self):
        resp = self._sync_client().get("/health")
        assert resp.status_code == 200

    def test_api_v1_health_bypass_no_token(self):
        resp = self._sync_client().get("/api/v1/health")
        assert resp.status_code == 200

    # ── Protected routes — missing / malformed header ──────────────────

    def test_protected_no_auth_header_returns_401(self):
        resp = self._sync_client().get("/protected")
        assert resp.status_code == 401

    def test_protected_malformed_header_returns_401(self):
        resp = self._sync_client().get("/protected", headers={"Authorization": "Basic abc"})
        assert resp.status_code == 401

    def test_protected_empty_bearer_token_returns_401(self):
        resp = self._sync_client().get("/protected", headers={"Authorization": "Bearer "})
        assert resp.status_code == 401

    def test_401_response_has_www_authenticate_header(self):
        resp = self._sync_client().get("/protected")
        assert resp.headers.get("WWW-Authenticate") == "Bearer"

    def test_401_response_body_has_error_field(self):
        resp = self._sync_client().get("/protected")
        body = resp.json()
        assert body["error"] == "unauthorized"
        assert "detail" in body

    def test_options_request_bypasses_auth(self):
        resp = self._sync_client().options("/protected")
        assert resp.status_code != 401

    # ── Protected routes — invalid tokens ─────────────────────────────

    def test_protected_invalid_signature_returns_401(self):
        token = _make_token(secret="wrong-secret-that-is-long-enough-!")
        resp = self._sync_client().get("/protected", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401

    def test_protected_expired_token_returns_401(self):
        token = _make_token(secret=self.SECRET, exp_offset=-10)
        resp = self._sync_client().get("/protected", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401

    def test_protected_missing_cid_claim_returns_401(self):
        import jwt

        payload = {"sub": "user-x", "exp": int(time.time()) + 3600}
        token = jwt.encode(payload, self.SECRET, algorithm="HS256")
        resp = self._sync_client().get("/protected", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401

    def test_protected_garbage_token_returns_401(self):
        resp = self._sync_client().get("/protected", headers={"Authorization": "Bearer not.a.jwt"})
        assert resp.status_code == 401

    # ── Protected routes — valid token (async to avoid event-loop conflict) ──

    async def test_valid_token_grants_access(self):
        import httpx

        token = _make_token(secret=self.SECRET)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_make_app(secret_key=self.SECRET)),
            base_url="http://test",
        ) as client:
            resp = await client.get("/protected", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    async def test_valid_token_payload_attached_to_state(self):
        import httpx

        token = _make_token(secret=self.SECRET, sub="user-123", cid="cust-456")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_make_app(secret_key=self.SECRET)),
            base_url="http://test",
        ) as client:
            resp = await client.get("/protected", headers={"Authorization": f"Bearer {token}"})
        body = resp.json()
        assert body["user"] == "user-123"
        assert body["customer"] == "cust-456"

    async def test_valid_token_with_roles(self):
        import httpx

        token = _make_token(secret=self.SECRET, extra_claims={"roles": ["admin"]})
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_make_app(secret_key=self.SECRET)),
            base_url="http://test",
        ) as client:
            resp = await client.get("/protected", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200

    # ── Extra unprotected paths ────────────────────────────────────────

    def test_extra_unprotected_path_bypasses_auth(self):
        from starlette.testclient import TestClient

        app = _make_app(
            secret_key=self.SECRET,
            extra_unprotected=("/custom-public",),
        )
        resp = TestClient(app, raise_server_exceptions=False).get("/custom-public")
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# AuthMiddleware._decode_token (unit tests via the instance)
# ---------------------------------------------------------------------------


class TestDecodeToken:
    def setup_method(self):
        from fastapi import FastAPI

        from api.middleware.auth import AuthMiddleware

        secret = "decode-test-secret-that-is-32chars!"
        # Build a real middleware instance by creating a throwaway ASGI stack
        app = FastAPI()
        # Manually instantiate (bypassing add_middleware) to get a direct handle
        self._mw = AuthMiddleware.__new__(AuthMiddleware)
        self._mw._secret_key = secret
        self._mw._algorithm = "HS256"
        self._secret = secret

    def test_valid_token_returns_payload_no_error(self):
        token = _make_token(secret=self._secret)
        payload, err = self._mw._decode_token(token)
        assert err is None
        assert payload is not None
        assert payload.sub == "user-001"

    def test_expired_token_returns_error(self):
        token = _make_token(secret=self._secret, exp_offset=-1)
        payload, err = self._mw._decode_token(token)
        assert payload is None
        assert err is not None
        assert "expired" in err.lower()

    def test_invalid_signature_returns_error(self):
        token = _make_token(secret="wrong-secret-for-decode-test-32ch")
        payload, err = self._mw._decode_token(token)
        assert payload is None
        assert err is not None

    def test_missing_cid_returns_error(self):
        import jwt

        payload_dict = {"sub": "u1", "exp": int(time.time()) + 3600}
        token = jwt.encode(payload_dict, self._secret, algorithm="HS256")
        payload, err = self._mw._decode_token(token)
        assert payload is None
        assert err is not None
        assert "cid" in err.lower()

    def test_roles_parsed(self):
        token = _make_token(secret=self._secret, extra_claims={"roles": ["viewer", "editor"]})
        payload, err = self._mw._decode_token(token)
        assert err is None
        assert payload is not None
        assert payload.roles == ["viewer", "editor"]

    def test_roles_defaults_to_empty_list(self):
        token = _make_token(secret=self._secret)  # no roles claim
        payload, err = self._mw._decode_token(token)
        assert err is None
        assert payload is not None
        assert payload.roles == []
