"""Клиент API DonationAlerts.

Работает от аккаунта проекта: `access_token` живёт недолго, поэтому клиент
сам обновляет его по `refresh_token` (OAuth, scope `oauth-user-show
oauth-donation-index`). Список донатов доступен только с правом
`oauth-donation-index`.

Важно: DonationAlerts выдаёт новый `refresh_token` при каждом обмене, поэтому
клиент не хранит токены сам — их сохранением занимается репозиторий
(`db.repositories.donation_token`).
"""

import time
from datetime import UTC, datetime, timedelta
from typing import Self

import httpx

from core.logger import logger
from services.donation_alerts.models import Donation

DEFAULT_API_URL = "https://www.donationalerts.com/api/v1"
DEFAULT_OAUTH_URL = "https://www.donationalerts.com/oauth"
DEFAULT_SCOPE = "oauth-user-show oauth-donation-index"


def _utc_now() -> datetime:
    """Текущее время UTC без tzinfo — так даты лежат в БД."""
    return datetime.now(UTC).replace(tzinfo=None)


def _seconds_left(expires_at: datetime) -> float:
    """Сколько секунд осталось до `expires_at` (naive-дата считается UTC)."""
    if expires_at.tzinfo is not None:
        expires_at = expires_at.astimezone(UTC).replace(tzinfo=None)
    return (expires_at - _utc_now()).total_seconds()


class DonationAlertsClient:
    """Асинхронный клиент API DonationAlerts."""

    def __init__(
        self,
        client_id: str | None,
        client_secret: str | None,
        refresh_token: str | None = None,
        access_token: str | None = None,
        api_url: str = DEFAULT_API_URL,
        oauth_url: str = DEFAULT_OAUTH_URL,
        scope: str = DEFAULT_SCOPE,
        timeout: float = 30.0,
        expires_at: datetime | None = None,
    ):
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.access_token = access_token
        self.api_url = api_url.rstrip("/")
        self.oauth_url = oauth_url.rstrip("/")
        self.scope = scope
        self.timeout = timeout
        # Когда истекает access_token (по монотонным часам процесса)
        self._expires_at: float | None = None
        if access_token and expires_at is not None:
            # Просроченный токен оставляем просроченным: `_get_token` его обновит.
            left = max(_seconds_left(expires_at), 0.0)
            self._expires_at = time.monotonic() + left
        self._client = httpx.AsyncClient(timeout=self.timeout)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Явное закрытие HTTP-клиента."""
        await self._client.aclose()

    @property
    def token_expires_at(self) -> datetime | None:
        """Когда истекает текущий access_token (UTC, без tzinfo)."""
        if self._expires_at is None:
            return None
        return _utc_now() + timedelta(seconds=self._expires_at - time.monotonic())

    async def _refresh(self) -> None:
        """Просит новый access_token по refresh_token."""
        if not (self.client_id and self.client_secret and self.refresh_token):
            raise RuntimeError(
                "DonationAlerts: не заданы client_id/client_secret/refresh_token"
            )

        response = await self._client.post(
            f"{self.oauth_url}/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": self.scope,
            },
            headers={"Accept": "application/json"},
        )
        if response.is_error:
            logger.error(
                "DonationAlerts: не удалось обновить токен (status=%s body=%r)",
                response.status_code,
                response.text[:300],
            )
            if response.status_code in (400, 401):
                logger.error(
                    "DonationAlerts: refresh_token больше не действует — получите "
                    "новый через tools/donation_alerts_oauth.py"
                )
            raise RuntimeError(
                f"DonationAlerts: не удалось обновить токен ({response.status_code})"
            )

        payload = response.json()
        new_refresh = payload.get("refresh_token")
        if new_refresh and new_refresh != self.refresh_token:
            # DonationAlerts одноразовый: старый после обмена уже не работает,
            # поэтому новый обязан попасть в базу (этим занимается репозиторий).
            logger.info("DonationAlerts: получили новый refresh_token")
        self.access_token = payload.get("access_token") or self.access_token
        self.refresh_token = new_refresh or self.refresh_token

        expires_in = payload.get("expires_in")
        if isinstance(expires_in, (int, float)) and expires_in > 0:
            self._expires_at = time.monotonic() + float(expires_in)
        else:
            self._expires_at = None

    async def _get_token(self) -> str:
        """Возвращает рабочий access_token, при необходимости обновляя его."""
        expired = self._expires_at is not None and time.monotonic() >= self._expires_at
        if self.access_token and not expired:
            return self.access_token
        if self.refresh_token:
            await self._refresh()
        if not self.access_token:
            raise RuntimeError("DonationAlerts: нет access_token")
        return self.access_token

    async def _request_donations(
        self, token: str, limit: int, page: int
    ) -> httpx.Response:
        # Документация описывает только `page`, по умолчанию отдаётся 30 донатов
        # на страницу. `limit` передаём как пожелание — лишний параметр API
        # игнорирует, а первая страница содержит последние донаты.
        return await self._client.get(
            f"{self.api_url}/alerts/donations",
            params={"limit": limit, "page": page},
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
        )

    async def get_donations(self, limit: int = 100, page: int = 1) -> list[Donation]:
        """Последние донаты аккаунта (свежие — первыми)."""
        token = await self._get_token()
        response = await self._request_donations(token, limit, page)

        # Токен мог отозвать пользователь панели — обновляем и повторяем один раз.
        if response.status_code == 401 and self.refresh_token:
            await self._refresh()
            response = await self._request_donations(self.access_token or "", limit, page)

        if response.is_error:
            logger.error(
                "DonationAlerts API error: status=%s body=%r",
                response.status_code,
                response.text[:300],
            )
            response.raise_for_status()

        payload = response.json()
        items = payload.get("data") if isinstance(payload, dict) else payload
        return [Donation.model_validate(item) for item in items or []]
