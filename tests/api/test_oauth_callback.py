"""Публичный коллбэк OAuth DonationAlerts (`GET /oauth/callback`).

Коллбэк заменяет ручное копирование `?code=` в терминал сервера: страница сама
меняет код на токены и кладёт пару в БД. Проверяем и успешный путь, и все
варианты отказа — по странице должно быть понятно, что случилось.
"""

from unittest.mock import AsyncMock

import httpx
import pytest

from core.config import DONATION_ALERTS_REDIRECT_URI
from db.repositories import DonationTokenRepository
from services.donation_alerts.oauth import OAuthError

CALLBACK = "/oauth/callback"


@pytest.fixture
def oauth_router(mocker):
    """Креды приложения: в тестах env пустой, без них коллбэк не работает."""
    from routers import oauth as module

    mocker.patch.object(module, "DONATION_ALERTS_CLIENT_ID", "test-client")
    mocker.patch.object(module, "DONATION_ALERTS_CLIENT_SECRET", "test-secret")
    return module


def _token_payload(**overrides) -> dict:
    payload = {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_in": 3600,
    }
    payload.update(overrides)
    return payload


async def test_callback_saves_tokens(client, oauth_router, mocker):
    exchange = mocker.patch.object(
        oauth_router, "exchange_code", AsyncMock(return_value=_token_payload())
    )
    save = mocker.patch.object(
        DonationTokenRepository, "save", AsyncMock(return_value=None)
    )

    response = await client.get(f"{CALLBACK}?code=the-code")

    assert response.status_code == 200
    assert "Токены обновлены" in response.text
    # Публичная страница с токенами не должна кэшироваться прокси
    assert response.headers["cache-control"] == "no-store"

    sent = exchange.await_args.kwargs
    assert sent["code"] == "the-code"
    # redirect_uri обязан совпадать с настройками приложения на DonationAlerts
    assert sent["redirect_uri"] == DONATION_ALERTS_REDIRECT_URI

    saved = save.await_args
    assert saved.args[1] == "donationalerts"
    assert saved.kwargs["access_token"] == "new-access"
    assert saved.kwargs["refresh_token"] == "new-refresh"
    assert saved.kwargs["expires_at"] is not None


async def test_callback_without_code_requires_admin_key(client, oauth_router):
    """Пустой адрес — подсказка об оплате, поэтому только для админа."""
    response = await client.get(CALLBACK)

    assert response.status_code == 404


async def test_callback_without_code_offers_authorize_link(client, oauth_router):
    response = await client.get(f"{CALLBACK}?key=test-admin-uuid")

    assert response.status_code == 200
    # Вход начинается с того же адреса: без ?code= показываем кнопку
    assert "/oauth/authorize?" in response.text
    assert "client_id=test-client" in response.text
    assert DONATION_ALERTS_REDIRECT_URI.replace("/", "%2F").replace(":", "%3A") in (
        response.text
    )


async def test_callback_reports_denied_access(client, oauth_router):
    response = await client.get(
        f"{CALLBACK}?error=access_denied&error_description=User+denied"
    )

    assert response.status_code == 400
    assert "Доступ не выдан" in response.text
    assert "User denied" in response.text


async def test_callback_shows_api_body_when_exchange_fails(client, oauth_router, mocker):
    mocker.patch.object(
        oauth_router,
        "exchange_code",
        AsyncMock(side_effect=OAuthError(401, '{"error":"invalid_client"}')),
    )

    response = await client.get(f"{CALLBACK}?code=bad")

    assert response.status_code == 502
    # Причина видна на странице: invalid_client новым входом не лечится
    assert "invalid_client" in response.text


async def test_callback_reports_network_error(client, oauth_router, mocker):
    mocker.patch.object(
        oauth_router,
        "exchange_code",
        AsyncMock(side_effect=httpx.ConnectError("boom")),
    )

    response = await client.get(f"{CALLBACK}?code=any")

    assert response.status_code == 502
    assert "DonationAlerts недоступен" in response.text


async def test_callback_without_access_token_in_response(client, oauth_router, mocker):
    mocker.patch.object(
        oauth_router,
        "exchange_code",
        AsyncMock(return_value={"refresh_token": "only-refresh"}),
    )
    save = mocker.patch.object(
        DonationTokenRepository, "save", AsyncMock(return_value=None)
    )

    response = await client.get(f"{CALLBACK}?code=any")

    assert response.status_code == 502
    save.assert_not_awaited()


async def test_callback_reports_save_failure(client, oauth_router, mocker):
    mocker.patch.object(
        oauth_router, "exchange_code", AsyncMock(return_value=_token_payload())
    )
    mocker.patch.object(
        DonationTokenRepository,
        "save",
        AsyncMock(side_effect=RuntimeError("db down")),
    )

    response = await client.get(f"{CALLBACK}?code=any")

    assert response.status_code == 500
    assert "Ошибка сохранения" in response.text


async def test_callback_requires_credentials(client, mocker):
    from routers import oauth as module

    mocker.patch.object(module, "DONATION_ALERTS_CLIENT_ID", None)
    mocker.patch.object(module, "DONATION_ALERTS_CLIENT_SECRET", None)

    response = await client.get(f"{CALLBACK}?code=any")

    assert response.status_code == 500
    assert "Не настроено" in response.text


async def test_callback_is_hidden_from_openapi(client):
    """Схема API в проде отключена целиком — коллбэка там тем более нет."""
    response = await client.get("/openapi.json")

    assert response.status_code == 404
