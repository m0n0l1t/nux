"""Репозиторий NuxGuard: дата окончания должна попадать в БД без таймзоны.

Колонка `services.expiration_date` — `TIMESTAMP WITHOUT TIME ZONE`, а asyncpg
не умеет писать туда aware datetime («can't subtract offset-naive and
offset-aware datetimes»), поэтому репозиторий обязан отдавать naive UTC.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from db.repositories import ServerRepository, ServiceRepository, WireGuardRepository
from services.amnezia.models_amnesia import CreateClientRequest


def _amnesia_client() -> MagicMock:
    """Клиент Amnesia, пригодный для `async with` и возвращающий VPN-клиента."""
    response = SimpleNamespace(
        client=SimpleNamespace(id="client-1", config="vpn://config"),
    )
    client = MagicMock()
    client.create_client = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


async def test_create_stores_naive_expiration_date(mocker):
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch(
        "db.repositories.wg.AmnesiaAdminClient", return_value=_amnesia_client()
    )
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    create_mock = mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(
        MagicMock(), user_id=1, name="Мой сервер", expiration_days=30
    )

    expiration = create_mock.await_args.kwargs["expiration_date"]
    assert expiration.tzinfo is None

    now = datetime.now(UTC).replace(tzinfo=None)
    assert timedelta(days=29, hours=23) < expiration - now < timedelta(days=30, hours=1)


async def test_create_sends_amneziawg3_protocol(mocker):
    """Протокол фиксирован в одном месте — регрессия на случай смены значения."""
    amnesia = _amnesia_client()
    mocker.patch("db.repositories.wg.AMNESIA_URL", "https://amnesia.test/")
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", "test-key")
    mocker.patch("db.repositories.wg.AmnesiaAdminClient", return_value=amnesia)
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )
    mocker.patch.object(ServiceRepository, "create", AsyncMock())

    await WireGuardRepository.create(MagicMock(), user_id=1, name="Мой сервер")

    request: CreateClientRequest = amnesia.create_client.await_args.args[0]
    assert request.protocol == "amneziawg3"


async def test_create_requires_amnesia_settings(mocker):
    """Без AMNESIA_URL/AMNESIA_API_KEY падаем с понятной ошибкой, а не 401."""
    mocker.patch("db.repositories.wg.AMNESIA_URL", None)
    mocker.patch("db.repositories.wg.AMNESIA_API_KEY", None)
    mocker.patch.object(
        ServerRepository, "select_best_server", AsyncMock(return_value="195.63.134.178")
    )

    try:
        await WireGuardRepository.create(MagicMock(), user_id=1, name="Мой сервер")
    except RuntimeError as error:
        assert "AMNESIA_URL" in str(error)
    else:
        raise AssertionError("ожидался RuntimeError")
