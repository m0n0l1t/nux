"""Тесты RemnawaveRepository: создание/удаление подписки и сборка имени."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import httpx

from core.config import REMNAWAVE_SUB_URL
from db.models import Service
from db.repositories import RemnawaveRepository, ServiceRepository


def _service(service_id: int = 5, **overrides) -> SimpleNamespace:
    data = {
        "id": service_id,
        "name": "Хитрый Барсук",
        "service_type": "remnawave",
        "link": "https://sub.example.com/uuid-5",
        "external_id": "uuid-5",
        "is_active": True,
        "expiration_date": datetime.now() + timedelta(days=30),
    }
    data.update(overrides)
    return SimpleNamespace(**data)


async def test_create_for_user_builds_technical_username(mocker):
    db = AsyncMock()
    mocker.patch.object(
        ServiceRepository,
        "get_by_user",
        AsyncMock(
            return_value=[
                _service(id=1, name="Барсук", service_type="remnawave"),
                _service(id=2, name="Сонный Кит", service_type="wireguard"),
            ]
        ),
    )
    create = mocker.patch.object(
        RemnawaveRepository, "create", AsyncMock(return_value=_service())
    )

    await RemnawaveRepository.create_for_user(db, 7)

    username = create.await_args.args[2]
    assert username.startswith("nux-7-")
    assert create.await_args.args[1] == 7
    display_name = create.await_args.kwargs["display_name"]
    assert display_name
    assert display_name != "Барсук"


async def test_create_for_user_respects_explicit_name(mocker):
    db = AsyncMock()
    mocker.patch.object(
        ServiceRepository, "get_by_user", AsyncMock(return_value=[])
    )
    create = mocker.patch.object(
        RemnawaveRepository, "create", AsyncMock(return_value=_service())
    )

    await RemnawaveRepository.create_for_user(db, 7, display_name="Моя подписка")

    assert create.await_args.kwargs["display_name"] == "Моя подписка"
    assert create.await_args.args[2].startswith("nux-7-")


def _panel_client(mocker, *, post_response: MagicMock | None = None) -> MagicMock:
    """Подменяет HTTP-клиент панели, возвращая мок с async-методами."""
    client = MagicMock()
    client.post = AsyncMock(return_value=post_response)
    client.delete = AsyncMock(return_value=MagicMock())
    client.aclose = AsyncMock()
    mocker.patch(
        "db.repositories.remnawave._panel_client", return_value=client
    )
    return client


async def test_create_uses_short_uuid_when_response_has_no_uuid(mocker):
    """Панель 3.x отдаёт пользователя без `uuid` (есть только id/shortUuid).

    Раньше это падало с `uuid Field required` внутри CreateUserResponseDto.
    """
    db = AsyncMock()
    created = mocker.patch.object(
        ServiceRepository, "create", AsyncMock(return_value=_service())
    )

    response = MagicMock()
    response.json.return_value = {
        "response": {
            "id": 26,
            "shortUuid": "abc123",
            "username": "nux-7-deadbeef",
            "subscriptionUrl": "https://sub.example.com/abc123",
        }
    }
    client = _panel_client(mocker, post_response=response)

    await RemnawaveRepository.create(db, 7, "nux-7-deadbeef")

    post_call = client.post.await_args
    assert post_call.args[0] == "/users"
    payload = post_call.kwargs["json"]
    assert payload["username"] == "nux-7-deadbeef"
    assert "expireAt" in payload  # camelCase-алиас из SDK-модели
    assert "uuid" not in payload

    kwargs = created.await_args.kwargs
    assert kwargs["service_type"] == "remnawave"
    assert kwargs["external_id"] == "26"
    assert kwargs["link"] == f"{REMNAWAVE_SUB_URL}abc123"
    client.aclose.assert_awaited_once()


async def test_delete_uses_numeric_id_in_panel_request(mocker):
    db = AsyncMock()
    deleted = mocker.patch.object(ServiceRepository, "delete", AsyncMock())
    client = _panel_client(mocker)
    service = _service(external_id="26", server_ip="https://panel.example.com")

    await RemnawaveRepository.delete(db, cast(Service, service))

    client.delete.assert_awaited_once_with("/users/26")
    deleted.assert_awaited_once()
    client.aclose.assert_awaited_once()


async def test_delete_logs_panel_error_but_removes_db_row(mocker):
    db = AsyncMock()
    deleted = mocker.patch.object(ServiceRepository, "delete", AsyncMock())
    client = _panel_client(mocker)
    client.delete = AsyncMock(side_effect=httpx.ConnectError("boom"))
    service = _service(external_id="26", server_ip="https://panel.example.com")

    await RemnawaveRepository.delete(db, cast(Service, service))

    deleted.assert_awaited_once()
    client.aclose.assert_awaited_once()
