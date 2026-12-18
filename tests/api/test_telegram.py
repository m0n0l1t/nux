"""Тесты привязки Telegram к аккаунту сайта. БД и Telegram замоканы."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from db.repositories import InviteRepository


async def test_connect_returns_code_and_deep_link(client, mocker):
    invite = SimpleNamespace(code="SOME-CODE", used_by_user_id=1)
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=invite))

    response = await client.post("/telegram/connect")

    assert response.status_code == 200
    data = response.json()
    assert data["code"] == "SOME-CODE"
    assert data["bot_username"]
    assert data["deep_link"].endswith("?start=SOME-CODE")


async def test_connect_rejects_already_linked(client, fake_user):
    fake_user.telegram_id = 123456

    response = await client.post("/telegram/connect")

    assert response.status_code == 400
    assert response.json()["detail"] == "Telegram already linked"


async def test_connect_without_invite(client, fake_user):
    fake_user.invite_code_used = None

    response = await client.post("/telegram/connect")

    assert response.status_code == 400
    assert response.json()["detail"] == "No invite code to link Telegram"


async def test_connect_rejects_foreign_invite(client, mocker):
    invite = SimpleNamespace(code="SOME-CODE", used_by_user_id=999)
    mocker.patch.object(InviteRepository, "get_by_code", AsyncMock(return_value=invite))

    response = await client.post("/telegram/connect")

    assert response.status_code == 400
    assert response.json()["detail"] == "No invite code to link Telegram"
