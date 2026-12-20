import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    DONATION_ALERTS_ACCESS_TOKEN,
    DONATION_ALERTS_API_URL,
    DONATION_ALERTS_CLIENT_ID,
    DONATION_ALERTS_CLIENT_SECRET,
    DONATION_ALERTS_OAUTH_URL,
    DONATION_ALERTS_REFRESH_TOKEN,
    DONATION_ALERTS_SCOPE,
    get_donation_plan,
)
from core.logger import logger
from db.models import DonationPayment
from db.repositories.nux_service import ServiceRepository
from services.donation_alerts.client import (
    DEFAULT_API_URL,
    DEFAULT_OAUTH_URL,
    DonationAlertsClient,
)

# Сколько последних донатов смотреть при проверке
DONATIONS_LIMIT = 100

CODE_PREFIX = "NUX"

# Допуск на округление суммы доната
AMOUNT_TOLERANCE = 0.01


def generate_code() -> str:
    """Короткий код для сообщения к донату: `NUX-1A2B3C4D`."""
    return f"{CODE_PREFIX}-{secrets.token_hex(4).upper()}"


def normalize_code(code: str) -> str:
    """Код в том виде, в каком он лежит в БД (код приходит из URL)."""
    return (code or "").strip().upper()


def _make_client() -> DonationAlertsClient:
    """Клиент DonationAlerts по настройкам из env."""
    return DonationAlertsClient(
        client_id=DONATION_ALERTS_CLIENT_ID,
        client_secret=DONATION_ALERTS_CLIENT_SECRET,
        refresh_token=DONATION_ALERTS_REFRESH_TOKEN,
        access_token=DONATION_ALERTS_ACCESS_TOKEN,
        api_url=DONATION_ALERTS_API_URL or DEFAULT_API_URL,
        oauth_url=DONATION_ALERTS_OAUTH_URL or DEFAULT_OAUTH_URL,
        scope=DONATION_ALERTS_SCOPE,
    )


class DonationRepository:
    @staticmethod
    async def create_intent(
        db: AsyncSession, user_id: int, service_id: int, plan_id: str
    ) -> DonationPayment:
        """Создаёт (или переиспользует) платёж с кодом и суммой доната."""
        plan = get_donation_plan(plan_id)
        if plan is None:
            raise ValueError("Неизвестный тариф")

        existing = await DonationRepository.get_pending(
            db, user_id, service_id, plan["days"]
        )
        if existing is not None:
            return existing

        payment = DonationPayment(
            user_id=user_id,
            service_id=service_id,
            code=generate_code(),
            amount=plan["amount"],
            currency=plan["currency"],
            days=plan["days"],
            status="pending",
        )
        db.add(payment)
        await db.commit()
        await db.refresh(payment)
        return payment

    @staticmethod
    async def get_by_id(
        db: AsyncSession, payment_id: int, user_id: int | None = None
    ) -> DonationPayment | None:
        query = select(DonationPayment).where(DonationPayment.id == payment_id)
        if user_id is not None:
            query = query.where(DonationPayment.user_id == user_id)
        result = await db.execute(query)
        return result.scalar_one_or_none()

    @staticmethod
    async def get_pending(
        db: AsyncSession, user_id: int, service_id: int, days: int
    ) -> DonationPayment | None:
        """Незавершённый платёж по той же услуге и тарифу, если он есть."""
        result = await db.execute(
            select(DonationPayment)
            .where(
                DonationPayment.user_id == user_id,
                DonationPayment.service_id == service_id,
                DonationPayment.days == days,
                DonationPayment.status == "pending",
            )
            .order_by(DonationPayment.created_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_code(db: AsyncSession, code: str) -> DonationPayment | None:
        """Платёж по коду из сообщения к донату (публичная страница оплаты)."""
        result = await db.execute(
            select(DonationPayment).where(
                DonationPayment.code == normalize_code(code)
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_by_external_id(db: AsyncSession, external_id: str) -> DonationPayment | None:
        result = await db.execute(
            select(DonationPayment).where(DonationPayment.external_id == external_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def list_by_user(db: AsyncSession, user_id: int) -> list[DonationPayment]:
        result = await db.execute(
            select(DonationPayment)
            .where(DonationPayment.user_id == user_id)
            .order_by(DonationPayment.created_at.desc())
        )
        return list(result.scalars().all())

    @staticmethod
    def _matches(donation, payment: DonationPayment) -> bool:
        """Совпадает ли донат с платежом: код в сообщении и достаточная сумма."""
        code = (payment.code or "").upper()
        message = (donation.message or "").upper()
        if not code or code not in message:
            return False

        currency = (donation.currency or "").upper()
        if currency and currency != (payment.currency or "").upper():
            return False

        try:
            amount = float(donation.amount)
        except (TypeError, ValueError):
            return False
        return amount + AMOUNT_TOLERANCE >= float(payment.amount)

    @staticmethod
    async def verify(db: AsyncSession, payment: DonationPayment) -> DonationPayment:
        """Проверяет донат в DonationAlerts и начисляет дни подписки.

        Ищет среди последних донатов тот, в сообщении которого есть код
        платежа, а сумма не меньше ожидаемой. Подтверждает платёж и добавляет
        дни услуге одной транзакцией. Один донат зачисляется один раз: его id
        сохраняется в `external_id`.
        """
        if payment.status == "success":
            return payment

        async with _make_client() as client:
            donations = await client.get_donations(limit=DONATIONS_LIMIT)

        match = None
        for donation in donations:
            if not DonationRepository._matches(donation, payment):
                continue
            used = await DonationRepository.get_by_external_id(db, str(donation.id))
            if used is not None and used.id != payment.id:
                continue
            match = donation
            break

        if match is None:
            return payment

        service = None
        if payment.service_id is not None:
            service = await ServiceRepository.get_by_id(
                db, payment.service_id, payment.user_id
            )

        payment.external_id = str(match.id)
        payment.message = (match.message or "")[:255] or None
        payment.status = "success"
        payment.completed_at = datetime.now(UTC).replace(tzinfo=None)

        if service is not None:
            ServiceRepository.extend_expiration(service, payment.days)
        else:
            # Донат пришёл, а услугу успели удалить — возвращать нечего.
            logger.warning(
                "DonationAlerts: платёж %s подтверждён, но услуга %s не найдена",
                payment.id,
                payment.service_id,
            )

        await db.commit()
        await db.refresh(payment)
        return payment
