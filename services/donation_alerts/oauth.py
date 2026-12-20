"""OAuth-вход в DonationAlerts: ссылка для браузера и обмен кода на токены.

`refresh_token` одноразовый и быстро протухает, поэтому потерянную пару
восстанавливают полным входом: пользователь разрешает доступ на сайте
DonationAlerts, приложение получает `?code=` на свой `redirect_uri` и меняет
его на токены. Обмен общий для роутера (`routers/oauth.py`) и скрипта
(`tools/donation_alerts_oauth.py`), чтобы набор полей не разъезжался.
"""

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

DEFAULT_TIMEOUT = 30.0


class OAuthError(RuntimeError):
    """DonationAlerts не принял запрос.

    Код ответа и тело храним отдельно: тело объясняет причину (`invalid_client`
    или `invalid_grant` лечатся по-разному), а показывать его нужно как есть.
    """

    def __init__(self, status_code: int, body: str):
        self.status_code = status_code
        self.body = body
        super().__init__(f"DonationAlerts вернул {status_code}: {body[:300]}")


def authorize_url(
    *, client_id: str, oauth_url: str, redirect_uri: str, scope: str
) -> str:
    """Ссылка, на которой пользователь разрешает доступ приложению."""
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": scope,
        }
    )
    return f"{oauth_url.rstrip('/')}/authorize?{query}"


async def exchange_code(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    oauth_url: str,
    redirect_uri: str,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict:
    """Меняет `?code=` на пару токенов.

    `redirect_uri` должен дословно совпадать с тем, на который DonationAlerts
    вернул код, иначе он ответит `invalid_grant`.
    """
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{oauth_url.rstrip('/')}/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
            headers={"Accept": "application/json"},
        )
    if response.is_error:
        raise OAuthError(response.status_code, response.text)
    return response.json()


def token_expires_at(payload: dict) -> datetime | None:
    """Когда истекает `access_token` (naive UTC — так даты лежат в БД)."""
    expires_in = payload.get("expires_in")
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        return datetime.now(UTC).replace(tzinfo=None) + timedelta(
            seconds=float(expires_in)
        )
    return None
