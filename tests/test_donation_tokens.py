"""Одноразовый refresh_token DonationAlerts и его сохранение в БД.

DonationAlerts выдаёт новый `refresh_token` при каждом обмене, а старый
аннулирует. Если не сохранить новый, доступ к API пропадает навсегда — именно
это случилось в проде, поэтому проверяем и обновление, и запись в базу.
"""

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from db.models import DonationAlertToken, DonationPayment
from db.repositories import DonationRepository, DonationTokenRepository
from db.repositories import donation as donation_repo_module
from services.donation_alerts.client import DonationAlertsClient

PROVIDER = "donationalerts"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _payment(**kwargs) -> DonationPayment:
    values = {
        "id": 5,
        "user_id": 1,
        "service_id": 3,
        "code": "NUX-1A2B3C4D",
        "amount": 100.0,
        "currency": "RUB",
        "days": 30,
        "status": "pending",
        "external_id": None,
        "message": None,
        "created_at": _utc_now(),
        "completed_at": None,
    }
    values.update(kwargs)
    return DonationPayment(**values)


def _token_response(**overrides) -> MagicMock:
    payload = {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_in": 3600,
    }
    payload.update(overrides)
    response = MagicMock()
    response.is_error = False
    response.json.return_value = payload
    return response


@pytest.fixture
async def da_client():
    """Клиент без сети: HTTP-запросы подменяет тест."""
    instance = DonationAlertsClient(
        client_id="id", client_secret="secret", refresh_token="old-refresh"
    )
    yield instance
    await instance.aclose()


# ---- Клиент ----

async def test_fresh_access_token_is_used_without_refresh(da_client, mocker):
    da_client.access_token = "fresh-access"
    da_client._expires_at = time.monotonic() + 3600
    post = mocker.patch.object(da_client._client, "post", AsyncMock())

    assert await da_client._get_token() == "fresh-access"
    post.assert_not_awaited()


async def test_expired_access_token_is_refreshed(da_client, mocker):
    da_client.access_token = "stale-access"
    # Просроченный токен: `_get_token` обязан сходить за новым
    da_client._expires_at = time.monotonic() - 1
    mocker.patch.object(
        da_client._client, "post", AsyncMock(return_value=_token_response())
    )

    token = await da_client._get_token()

    assert token == "new-access"
    assert da_client.refresh_token == "new-refresh"
    # Время истечения нужно, чтобы не обновлять токен на каждой проверке
    assert da_client.token_expires_at is not None


async def test_expires_at_parameter_marks_token_as_expired(mocker):
    past = _utc_now() - timedelta(minutes=1)
    instance = DonationAlertsClient(
        client_id="id",
        client_secret="secret",
        access_token="stale-access",
        refresh_token="old-refresh",
        expires_at=past,
    )
    post = mocker.patch.object(
        instance._client, "post", AsyncMock(return_value=_token_response())
    )

    assert await instance._get_token() == "new-access"
    post.assert_awaited_once()
    await instance.aclose()


async def test_refresh_error_logs_body(da_client, mocker, caplog):
    response = MagicMock()
    response.is_error = True
    response.status_code = 401
    response.text = '{"error":"invalid_grant"}'
    mocker.patch.object(da_client._client, "post", AsyncMock(return_value=response))

    with pytest.raises(RuntimeError), caplog.at_level("ERROR"):
        await da_client._get_token()

    # Причина 401 должна быть видна в логе: invalid_client и invalid_grant
    # лечатся по-разному
    assert "invalid_grant" in caplog.text


# ---- Сохранение токенов ----

async def test_save_from_client_stores_rotated_tokens(db_session, mocker):
    db_session.add = MagicMock()  # в SQLAlchemy `add` синхронный
    mocker.patch.object(
        DonationTokenRepository, "get", AsyncMock(return_value=None)
    )
    client = SimpleNamespace(
        access_token="new-access",
        refresh_token="new-refresh",
        token_expires_at=_utc_now() + timedelta(hours=1),
    )

    saved = await DonationTokenRepository.save_from_client(
        db_session, PROVIDER, client, stored=None
    )

    assert saved is True
    db_session.commit.assert_awaited()


async def test_save_from_client_skips_unchanged_tokens(db_session):
    stored = DonationAlertToken(
        provider=PROVIDER,
        access_token="same-access",
        refresh_token="same-refresh",
    )
    client = SimpleNamespace(
        access_token="same-access",
        refresh_token="same-refresh",
        token_expires_at=None,
    )

    saved = await DonationTokenRepository.save_from_client(
        db_session, PROVIDER, client, stored
    )

    assert saved is False
    db_session.commit.assert_not_awaited()


async def test_save_from_client_skips_client_without_token(db_session):
    client = SimpleNamespace(
        access_token=None, refresh_token="ref", token_expires_at=None
    )

    saved = await DonationTokenRepository.save_from_client(
        db_session, PROVIDER, client
    )

    assert saved is False
    db_session.commit.assert_not_awaited()


# ---- Клиент собирается по токенам из БД ----

async def test_make_client_prefers_stored_tokens(mocker):
    mocker.patch.object(
        donation_repo_module, "DONATION_ALERTS_ACCESS_TOKEN", "env-access"
    )
    mocker.patch.object(
        donation_repo_module, "DONATION_ALERTS_REFRESH_TOKEN", "env-refresh"
    )
    stored = DonationAlertToken(
        provider=PROVIDER,
        access_token="db-access",
        refresh_token="db-refresh",
        expires_at=_utc_now() + timedelta(hours=1),
    )

    client = donation_repo_module._make_client(stored)

    assert client.access_token == "db-access"
    assert client.refresh_token == "db-refresh"
    assert client.token_expires_at is not None
    await client.aclose()


async def test_make_client_without_stored_tokens_uses_env(mocker):
    mocker.patch.object(
        donation_repo_module, "DONATION_ALERTS_ACCESS_TOKEN", "env-access"
    )
    mocker.patch.object(
        donation_repo_module, "DONATION_ALERTS_REFRESH_TOKEN", "env-refresh"
    )

    client = donation_repo_module._make_client()

    assert client.access_token == "env-access"
    assert client.refresh_token == "env-refresh"
    await client.aclose()


# ---- Проверка платежа берёт токены из БД и возвращает новые ----

def _client_stub(donations: list) -> MagicMock:
    stub = MagicMock()
    stub.access_token = "new-access"
    stub.refresh_token = "new-refresh"
    stub.token_expires_at = None
    stub.get_donations = AsyncMock(return_value=donations)
    stub.__aenter__ = AsyncMock(return_value=stub)
    stub.__aexit__ = AsyncMock(return_value=False)
    return stub


async def test_verify_uses_stored_tokens_and_saves_rotation(db_session, mocker):
    stored = DonationAlertToken(
        provider=PROVIDER,
        access_token="db-access",
        refresh_token="db-refresh",
    )
    get_tokens = mocker.patch.object(
        DonationTokenRepository, "get", AsyncMock(return_value=stored)
    )
    stub = _client_stub([])
    make_client = mocker.patch.object(
        donation_repo_module, "_make_client", return_value=stub
    )
    save = mocker.patch.object(
        DonationTokenRepository, "save_from_client", AsyncMock(return_value=True)
    )

    payment = await DonationRepository.verify(db_session, _payment())

    assert payment.status == "pending"
    get_tokens.assert_awaited_once_with(db_session, PROVIDER)
    make_client.assert_called_once_with(stored)
    # Новый refresh_token сохраняем сразу после запроса
    save.assert_awaited_once_with(db_session, PROVIDER, stub, stored)


async def test_verify_credits_payment_and_service(db_session, mocker):
    payment = _payment()
    donation = SimpleNamespace(
        id=77,
        message="Оплата NUX-1A2B3C4D",
        amount=100.0,
        currency="RUB",
    )
    mocker.patch.object(
        DonationTokenRepository, "get", AsyncMock(return_value=None)
    )
    mocker.patch.object(
        DonationTokenRepository, "save_from_client", AsyncMock(return_value=True)
    )
    mocker.patch.object(
        DonationRepository, "get_by_external_id", AsyncMock(return_value=None)
    )
    # Зачёты донатов живут в отдельной таблице — здесь обходимся без БД
    mocker.patch.object(
        DonationRepository, "_credited", AsyncMock(return_value={})
    )
    db_session.add = MagicMock()
    service = SimpleNamespace(id=3, name="Услуга")
    mocker.patch(
        "db.repositories.donation.ServiceRepository.get_by_id",
        AsyncMock(return_value=service),
    )
    extend = mocker.patch(
        "db.repositories.donation.ServiceRepository.extend_expiration", MagicMock()
    )
    mocker.patch.object(
        donation_repo_module, "_make_client", return_value=_client_stub([donation])
    )

    result = await DonationRepository.verify(db_session, payment)

    assert result.status == "success"
    assert result.external_id == "77"
    extend.assert_called_once_with(service, payment.days)
    db_session.commit.assert_awaited()
