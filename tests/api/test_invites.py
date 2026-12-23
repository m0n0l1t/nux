"""Тесты инвайтов. Репозитории замоканы."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import InviteRepository


def _invite_dict(**overrides):
    data = {
        "id": 1,
        "code": "abc-123",
        "creator_user_id": 1,
        "used_by_user_id": None,
        "created_at": datetime.now(),
        "used_at": None,
        "expires_at": None,
    }
    data.update(overrides)
    return data


async def test_create_invite(client, mocker):
    mocker.patch.object(InviteRepository, "create", AsyncMock(return_value=_invite_dict()))

    response = await client.post("/invites", json={})

    assert response.status_code == 200
    data = response.json()
    assert data["code"] == "abc-123"
    assert data["creator_user_id"] == 1
    # Сразу отдаём готовую ссылку на регистрацию с подставленным кодом
    assert data["registration_url"].endswith("/?invite=abc-123")


async def test_list_invites(client, mocker):
    mocker.patch.object(
        InviteRepository,
        "get_by_creator",
        AsyncMock(return_value=[_invite_dict(), _invite_dict(id=2, code="def-456")]),
    )

    response = await client.get("/invites")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert {item["code"] for item in data} == {"abc-123", "def-456"}
    assert all(item["registration_url"].endswith(f"?invite={item['code']}") for item in data)


async def test_invite_summary_counts_only_available(client, fake_user, mocker):
    """Кабинет живёт счётчиками: рабочие ссылки и остаток лимита."""
    fake_user.invite_quota = 4
    mocker.patch.object(
        InviteRepository,
        "get_by_creator",
        AsyncMock(
            return_value=[
                SimpleNamespace(**_invite_dict()),
                SimpleNamespace(**_invite_dict(id=2, code="def-456", used_by_user_id=7)),
                SimpleNamespace(
                    **_invite_dict(
                        id=3,
                        code="old-789",
                        expires_at=datetime.now() - timedelta(days=1),
                    )
                ),
            ]
        ),
    )

    response = await client.get("/invites/summary")

    assert response.status_code == 200
    data = response.json()
    assert data["unused"] == 1
    assert data["used"] == 1
    assert data["quota"] == 4
    assert data["remaining"] == 3
    # Использованные и просроченные ссылки до интерфейса не доходят
    assert [item["code"] for item in data["invites"]] == ["abc-123"]
    assert data["invites"][0]["registration_url"].endswith("/?invite=abc-123")


async def test_invite_summary_without_quota(client, fake_user, mocker):
    """Без лимита `remaining` — null, интерфейс пишет «без ограничений»."""
    fake_user.invite_quota = None
    mocker.patch.object(
        InviteRepository,
        "get_by_creator",
        AsyncMock(return_value=[SimpleNamespace(**_invite_dict())]),
    )

    data = (await client.get("/invites/summary")).json()

    assert data["unused"] == 1
    assert data["remaining"] is None
