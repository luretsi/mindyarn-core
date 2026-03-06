"""Integration tests for the authentication endpoints."""

from __future__ import annotations

import uuid

import pytest
import httpx
from httpx import ASGITransport

from security.auth import clear_revoked_tokens

_BASE_URL = "http://localhost"


@pytest.fixture(scope="module")
def app():
    from api.main import create_app  # noqa: PLC0415

    clear_revoked_tokens()
    return create_app()


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


def _register_payload() -> dict[str, str]:
    unique = uuid.uuid4().hex[:8]
    return {
        "email": f"auth-{unique}@example.com",
        "password": "correct horse battery staple",
        "display_name": "Auth Test",
    }


async def test_register_login_refresh_logout_and_me(app):
    payload = _register_payload()

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
        register_response = await client.post("/api/v1/auth/register", json=payload)
        assert register_response.status_code == 201, register_response.text
        register_body = register_response.json()
        assert register_body["user"]["email"] == payload["email"]
        assert register_body["access_token"]
        assert register_body["refresh_token"]

        login_response = await client.post(
            "/api/v1/auth/login",
            json={"email": payload["email"], "password": payload["password"]},
        )
        assert login_response.status_code == 200, login_response.text
        login_body = login_response.json()

        me_response = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {login_body['access_token']}"},
        )
        assert me_response.status_code == 200, me_response.text
        assert me_response.json()["customer_id"] == login_body["user"]["customer_id"]

        refresh_response = await client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": login_body["refresh_token"]},
        )
        assert refresh_response.status_code == 200, refresh_response.text
        refresh_body = refresh_response.json()
        assert refresh_body["access_token"] != login_body["access_token"]

        logout_response = await client.post(
            "/api/v1/auth/logout",
            json={"refresh_token": refresh_body["refresh_token"]},
            headers={"Authorization": f"Bearer {refresh_body['access_token']}"},
        )
        assert logout_response.status_code == 200, logout_response.text
        assert logout_response.json()["revoked"] >= 1

        rejected_response = await client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {refresh_body['access_token']}"},
        )
        assert rejected_response.status_code == 401


async def test_login_rejects_wrong_password(app):
    payload = _register_payload()

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
        register_response = await client.post("/api/v1/auth/register", json=payload)
        assert register_response.status_code == 201, register_response.text

        login_response = await client.post(
            "/api/v1/auth/login",
            json={"email": payload["email"], "password": "wrong password"},
        )
        assert login_response.status_code == 401


async def test_register_rejects_passwords_longer_than_bcrypt_limit(app):
    payload = _register_payload()
    payload["password"] = "p" * 80

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url=_BASE_URL) as client:
        register_response = await client.post("/api/v1/auth/register", json=payload)
        assert register_response.status_code == 422, register_response.text
        assert "at most 72 bytes" in register_response.json()["detail"]
