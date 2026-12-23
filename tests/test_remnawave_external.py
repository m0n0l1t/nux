"""Привязка существующих подписок Remnawave к пользователям.

Проверяем разбор ответа панели (`GET /users`) и создание записи сервиса:
внешний API и БД замоканы, в сеть ничего не уходит.
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from core.config import REMNAWAVE_BASE_URL
from db.repositories import RemnawaveRepository, ServiceRepository
from db.repositories.remnawave import _panel_datetime, _panel_user_active


def _db_with_known(external_ids: list[str]) -> AsyncMock:
    """Мок сессии: `execute(...).scalars().all()` отдаёт известные external_id."""
    session = AsyncMock()
    result = MagicMock()
    result.scalars.return_value.all.return_value = list(external_ids)
    session.execute.return_value = result
    return session


def _panel_client(pages: list[dict]) -> MagicMock:
    """Мок клиента панели: `get` по очереди отдаёт страницы пользователей."""
    client = MagicMock()
    responses = []
    for page in pages:
        response = MagicMock()
        response.json.return_value = {"response": page}
        response.raise_for_status.return_value = None
        responses.append(response)
    client.get = AsyncMock(side_effect=responses)
    client.aclose = AsyncMock()
    return client


async def test_list_external_users_filters_known_and_builds_link(mocker):
    mocker.patch("db.repositories.remnawave.REMNAWAVE_SUB_URL", "https://sub.test/")
    client = _panel_client(
        [
            {
                "users": [
                    {
                        "id": 42,
                        "username": "nux-42-abcd",
                        "shortUuid": "abcd",
                        "expireAt": "2026-01-01T00:00:00.000Z",
                        "status": "ACTIVE",
                    },
                    {
                        "id": 7,
                        "username": "already-linked",
                        "shortUuid": "zzzz",
                        "expireAt": "2026-01-01T00:00:00.000Z",
                        "status": "ACTIVE",
                    },
                ],
                "total": 2,
            }
        ]
    )
    mocker.patch("db.repositories.remnawave._panel_client", return_value=client)

    external = await RemnawaveRepository.list_external_users(_db_with_known(["7"]))

    assert len(external) == 1
    item = external[0]
    assert item["external_id"] == "42"
    assert item["name"] == "nux-42-abcd"
    assert item["link"] == "https://sub.test/abcd"
    assert item["expiration_date"] == datetime(2026, 1, 1)
    assert item["is_active"] is True
    client.aclose.assert_awaited_once()


async def test_list_external_users_prefers_subscription_url(mocker):
    client = _panel_client(
        [
            {
                "users": [
                    {
                        "id": 5,
                        "username": "old",
                        "subscriptionUrl": "https://panel.test/sub/xyz",
                        "expireAt": "2025-12-31T21:00:00+00:00",
                        "isActive": False,
                    }
                ],
                "total": 1,
            }
        ]
    )
    mocker.patch("db.repositories.remnawave._panel_client", return_value=client)

    external = await RemnawaveRepository.list_external_users(_db_with_known([]))

    assert external[0]["link"] == "https://panel.test/sub/xyz"
    assert external[0]["is_active"] is False


async def test_list_external_users_rejects_unexpected_shape(mocker):
    client = MagicMock()
    response = MagicMock()
    response.json.return_value = {"response": {"unexpected": True}}
    response.raise_for_status.return_value = None
    client.get = AsyncMock(return_value=response)
    client.aclose = AsyncMock()
    mocker.patch("db.repositories.remnawave._panel_client", return_value=client)

    try:
        await RemnawaveRepository.list_external_users(_db_with_known([]))
    except RuntimeError as error:
        assert "Неожиданный ответ Remnawave" in str(error)
    else:  # pragma: no cover - защита от тихой ошибки
        raise AssertionError("ожидалась RuntimeError")
    client.aclose.assert_awaited_once()


async def test_attach_external_user_stores_external_id(mocker):
    created = SimpleNamespace(id=33, name="nux-42-abcd")
    create = mocker.patch.object(
        ServiceRepository, "create", AsyncMock(return_value=created)
    )

    service = await RemnawaveRepository.attach_external_user(
        AsyncMock(),
        7,
        name="nux-42-abcd",
        panel_user_id=42,
        link="https://sub.test/abcd",
        expires_at=datetime(2026, 1, 1, tzinfo=UTC),
        is_active=False,
    )

    assert service is created
    kwargs = create.await_args.kwargs
    assert kwargs["user_id"] == 7
    assert kwargs["service_type"] == "remnawave"
    assert kwargs["external_id"] == "42"
    assert kwargs["server_ip"] == REMNAWAVE_BASE_URL
    assert kwargs["is_active"] is False
    # Даты хранятся naive UTC — как и в остальных моделях
    assert kwargs["expiration_date"].tzinfo is None
    assert kwargs["expiration_date"] == datetime(2026, 1, 1)


def test_panel_datetime_parses_iso_and_z():
    assert _panel_datetime("2026-01-01T00:00:00.000Z") == datetime(2026, 1, 1)
    assert _panel_datetime("2026-01-01T03:00:00+03:00") == datetime(2026, 1, 1)
    assert _panel_datetime(None) is None
    assert _panel_datetime("not-a-date") is None


def test_panel_user_active_uses_status_then_flag():
    assert _panel_user_active({"status": "ACTIVE"}) is True
    assert _panel_user_active({"status": "EXPIRED"}) is False
    assert _panel_user_active({"isActive": False}) is False
    assert _panel_user_active({}) is True
