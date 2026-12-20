"""Токены приложения DonationAlerts.

DonationAlerts выдаёт новый `refresh_token` при каждом обновлении, а старый
после этого перестаёт работать. Поэтому актуальная пара токенов лежит в БД:
значение из env годится только для первой авторизации.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import DonationAlertToken


def _utc_now() -> datetime:
    """Naive UTC — в таком виде даты лежат в БД."""
    return datetime.now(UTC).replace(tzinfo=None)


class DonationTokenRepository:
    @staticmethod
    async def get(db: AsyncSession, provider: str) -> DonationAlertToken | None:
        """Сохранённая пара токенов провайдера."""
        result = await db.execute(
            select(DonationAlertToken).where(DonationAlertToken.provider == provider)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def save(
        db: AsyncSession,
        provider: str,
        access_token: str,
        refresh_token: str | None = None,
        expires_at: datetime | None = None,
    ) -> DonationAlertToken:
        """Записывает пару токенов, заменяя прежнюю."""
        token = await DonationTokenRepository.get(db, provider)
        if token is None:
            token = DonationAlertToken(provider=provider)
            db.add(token)
        token.access_token = access_token
        token.refresh_token = refresh_token
        token.expires_at = expires_at
        token.updated_at = _utc_now()
        await db.commit()
        return token

    @staticmethod
    async def save_from_client(
        db: AsyncSession, provider: str, client, stored: DonationAlertToken | None = None
    ) -> bool:
        """Сохраняет токены клиента, если они отличаются от лежащих в БД.

        Возвращает `True`, если запись была. Вызывается сразу после запроса к
        API: новый `refresh_token` нельзя потерять, иначе доступ пропадёт.
        """
        if not client.access_token:
            return False

        if stored is None:
            stored = await DonationTokenRepository.get(db, provider)
        if (
            stored is not None
            and stored.access_token == client.access_token
            and stored.refresh_token == client.refresh_token
        ):
            return False

        await DonationTokenRepository.save(
            db,
            provider,
            access_token=client.access_token,
            refresh_token=client.refresh_token,
            expires_at=client.token_expires_at,
        )
        return True
