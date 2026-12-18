"""Тесты аутентификации. Репозитории замоканы — БД не используется."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import InviteRepository, UserRepository

REGISTER_PAYLOAD = {
    "username": "tester",
    "password": "strongpass",
    "invite_code": "SOME-CODE",
}


async def test_register_invalid_invite(client, mocker):
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=None))

    response = await client.post("/auth/register", json=REGISTER_PAYLOAD)

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid invite"


async def test_register_expired_invite(client, mocker):
    expired = SimpleNamespace(
        code="SOME-CODE",
        expires_at=datetime.now() - timedelta(days=1),
    )
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=expired))

    response = await client.post("/auth/register", json=REGISTER_PAYLOAD)

    assert response.status_code == 400
    assert response.json()["detail"] == "Invite expired"


async def test_register_username_taken(client, mocker):
    invite = SimpleNamespace(code="SOME-CODE", expires_at=None)
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=invite))
    mocker.patch.object(
        UserRepository,
        "get_by_username",
        AsyncMock(return_value=SimpleNamespace(id=2, username="tester")),
    )

    response = await client.post("/auth/register", json=REGISTER_PAYLOAD)

    assert response.status_code == 400
    assert response.json()["detail"] == "Username exists"


async def test_register_success(client, mocker):
    invite = SimpleNamespace(code="SOME-CODE", expires_at=None, used_by_user_id=None, used_at=None)
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=invite))
    mocker.patch.object(UserRepository, "get_by_username", AsyncMock(return_value=None))
    mocker.patch.object(
        UserRepository,
        "create",
        AsyncMock(return_value=SimpleNamespace(id=42, username="tester")),
    )

    response = await client.post("/auth/register", json=REGISTER_PAYLOAD)

    assert response.status_code == 200
    assert response.json() == {"message": "Registered", "user_id": 42}


async def test_login_invalid_credentials(client, mocker):
    mocker.patch.object(UserRepository, "authenticate", AsyncMock(return_value=None))

    response = await client.post(
        "/auth/token",
        json={"username": "tester", "password": "wrong"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid credentials"


async def test_login_success_returns_token(client, mocker):
    mocker.patch.object(
        UserRepository,
        "authenticate",
        AsyncMock(return_value=SimpleNamespace(id=42, username="tester")),
    )

    response = await client.post(
        "/auth/token",
        json={"username": "tester", "password": "strongpass"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
