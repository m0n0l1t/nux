"""OAuth-вход DonationAlerts: ссылка авторизации, обмен кода, срок жизни токена.

Вход нужен, когда `refresh_token` сожжён: приложение больше не может читать
донаты и оплата встаёт. Проверяем, что ссылка собирается по правилам
DonationAlerts, а обмен кода отправляет ровно те поля, которых ждёт API.
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.donation_alerts import oauth as oauth_module
from services.donation_alerts.oauth import (
    OAuthError,
    authorize_url,
    exchange_code,
    token_expires_at,
)

OAUTH_URL = "https://www.donationalerts.com/oauth"


def _http_client(mocker, response):
    """Подменяет httpx.AsyncClient: запросы в тестах не уходят в сеть."""
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    mocker.patch.object(oauth_module.httpx, "AsyncClient", return_value=client)
    return client


def _response(payload=None, *, status_code=200, text=""):
    response = MagicMock()
    response.status_code = status_code
    response.is_error = status_code >= 400
    response.text = text
    response.json.return_value = payload or {}
    return response


def test_authorize_url_contains_redirect_and_scope():
    url = authorize_url(
        client_id="24439",
        oauth_url=OAUTH_URL,
        redirect_uri="https://app.nuxclubs.org/oauth/callback",
        scope="oauth-user-show oauth-donation-index",
    )

    assert url.startswith(f"{OAUTH_URL}/authorize?")
    # redirect_uri и scope уходят закодированными: их пробелы и слэши
    # в query-строке иначе ломают разбор у DonationAlerts
    assert "client_id=24439" in url
    assert "redirect_uri=https%3A%2F%2Fapp.nuxclubs.org%2Foauth%2Fcallback" in url
    assert "response_type=code" in url
    assert "scope=oauth-user-show+oauth-donation-index" in url


def test_authorize_url_tolerates_trailing_slash():
    url = authorize_url(
        client_id="1", oauth_url=f"{OAUTH_URL}/", redirect_uri="https://x/y", scope="s"
    )

    assert f"{OAUTH_URL}/authorize?" in url
    assert "//authorize" not in url


async def test_exchange_code_sends_authorization_code_grant(mocker):
    client = _http_client(
        mocker, _response({"access_token": "a", "refresh_token": "r", "expires_in": 3600})
    )

    payload = await exchange_code(
        code="the-code",
        client_id="cid",
        client_secret="secret",
        oauth_url=OAUTH_URL,
        redirect_uri="https://app.nuxclubs.org/oauth/callback",
    )

    assert payload["access_token"] == "a"
    sent = client.post.await_args
    assert sent.args[0] == f"{OAUTH_URL}/token"
    assert sent.kwargs["data"] == {
        "grant_type": "authorization_code",
        "client_id": "cid",
        "client_secret": "secret",
        "redirect_uri": "https://app.nuxclubs.org/oauth/callback",
        "code": "the-code",
    }


async def test_exchange_code_raises_with_response_body(mocker):
    _http_client(
        mocker,
        _response(status_code=401, text='{"error":"invalid_client"}'),
    )

    with pytest.raises(OAuthError) as exc_info:
        await exchange_code(
            code="bad",
            client_id="cid",
            client_secret="secret",
            oauth_url=OAUTH_URL,
            redirect_uri="https://app.nuxclubs.org/oauth/callback",
        )

    # Тело ответа объясняет причину: invalid_client лечится не новым входом
    assert exc_info.value.status_code == 401
    assert "invalid_client" in exc_info.value.body


def test_token_expires_at_is_naive_utc():
    expires_at = token_expires_at({"expires_in": 3600})

    assert expires_at is not None
    assert expires_at.tzinfo is None  # в БД даты лежат без таймзоны
    expected = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=3600)
    assert abs((expires_at - expected).total_seconds()) < 5


@pytest.mark.parametrize("payload", [{}, {"expires_in": None}, {"expires_in": 0}])
def test_token_expires_at_without_lifetime(payload):
    assert token_expires_at(payload) is None
