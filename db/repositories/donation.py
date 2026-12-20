import asyncio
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
from db.models import DonationAlertToken, DonationPayment
from db.repositories.donation_token import DonationTokenRepository
from db.repositories.nux_service import ServiceRepository
from services.donation_alerts.client import (
    DEFAULT_API_URL,
    DEFAULT_OAUTH_URL,
    DonationAlertsClient,
)

# Ключ провайдера в таблице `donation_alert_tokens`
TOKEN_PROVIDER = "donationalerts"

# Обновление токена — операция на весь процесс: DonationAlerts выдаёт новый
# `refresh_token` при каждом обмене, поэтому два параллельных обновления
# оставили бы в базе мёртвую пару.
_token_lock = asyncio.Lock()

# Сколько последних донатов смотреть при проверке. API отдаёт их
# страницами по 30 — для свежего платежа хватает первой.
DONATIONS_LIMIT = 100

CODE_PREFIX = "NUX"

# Допуск на округление суммы доната
AMOUNT_TOLERANCE = 0.01

# Сколько донатов печатать в логе, когда платёж не подтвердился
LOG_DONATIONS = 5

# Причина отказа в сверке: код не найден в сообщении доната
NO_CODE_REASON = "в сообщении нет кода"


def generate_code() -> str:
    """Короткий код для сообщения к донату: `NUX-1A2B3C4D`."""
    return f"{CODE_PREFIX}-{secrets.token_hex(4).upper()}"


def normalize_code(code: str) -> str:
    """Код в том виде, в каком он лежит в БД (код приходит из URL)."""
    return (code or "").strip().upper()


def _make_client(stored: DonationAlertToken | None = None) -> DonationAlertsClient:
    """Клиент DonationAlerts по настройкам из env и сохранённым токенам.

    Токены из БД важнее env: `refresh_token` в env годится только для первой
    авторизации, после первого обмена DonationAlerts его аннулирует.
    """
    return DonationAlertsClient(
        client_id=DONATION_ALERTS_CLIENT_ID,
        client_secret=DONATION_ALERTS_CLIENT_SECRET,
        refresh_token=(stored.refresh_token if stored else None)
        or DONATION_ALERTS_REFRESH_TOKEN,
        access_token=(stored.access_token if stored else None)
        or DONATION_ALERTS_ACCESS_TOKEN,
        api_url=DONATION_ALERTS_API_URL or DEFAULT_API_URL,
        oauth_url=DONATION_ALERTS_OAUTH_URL or DEFAULT_OAUTH_URL,
        scope=DONATION_ALERTS_SCOPE,
        expires_at=stored.expires_at if stored else None,
    )


async def _fetch_donations(db: AsyncSession) -> list:
    """Последние донаты с сохранением обновлённых токенов.

    Новый `refresh_token` пишем в БД сразу после запроса и даже если запрос
    упал: потерять его — значит потерять доступ к API навсегда.
    """
    async with _token_lock:
        stored = await DonationTokenRepository.get(db, TOKEN_PROVIDER)
        async with _make_client(stored) as client:
            try:
                return await client.get_donations(limit=DONATIONS_LIMIT)
            finally:
                await DonationTokenRepository.save_from_client(
                    db, TOKEN_PROVIDER, client, stored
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
    def _match_problem(donation, payment: DonationPayment) -> str | None:
        """Почему донат не подходит платежу (`None` — подходит).

        Причина нужна для лога: по ней видно, опечатался ли донор в коде,
        недоплатил или перевёл деньги в другой валюте.
        """
        code = (payment.code or "").upper()
        message = (donation.message or "").upper()
        if not code or code not in message:
            return NO_CODE_REASON

        currency = (donation.currency or "").upper()
        if currency and currency != (payment.currency or "").upper():
            return f"валюта {currency} вместо {payment.currency}"

        try:
            amount = float(donation.amount)
        except (TypeError, ValueError):
            return f"сумма {donation.amount!r} не читается как число"
        if amount + AMOUNT_TOLERANCE < float(payment.amount):
            return f"сумма {amount:g} меньше {float(payment.amount):g}"
        return None

    @staticmethod
    def _matches(donation, payment: DonationPayment) -> bool:
        """Совпадает ли донат с платежом: код в сообщении и достаточная сумма."""
        return DonationRepository._match_problem(donation, payment) is None

    @staticmethod
    def _describe(donation, message_limit: int = 60) -> str:
        """Донат одной строкой для лога: id, сумма, валюта и начало сообщения."""
        try:
            amount = f"{float(donation.amount):g}"
        except (TypeError, ValueError):
            amount = str(donation.amount)
        message = " ".join((donation.message or "").split())
        if len(message) > message_limit:
            message = message[:message_limit] + "…"
        return f"#{donation.id} {amount} {donation.currency or '?'} «{message}»"

    @staticmethod
    def _log_miss(
        payment: DonationPayment, donations: list, code_seen: list[str]
    ) -> None:
        """Пишет в лог, почему платёж не подтвердился и что вообще пришло."""
        expected = f"{float(payment.amount):g} {payment.currency or ''}".strip()
        prefix = f"DonationAlerts: платёж {payment.id} ({payment.code}, ожидается {expected})"

        if not donations:
            logger.warning("%s не подтверждён — API вернул пустой список донатов", prefix)
            return

        if code_seen:
            logger.warning(
                "%s не подтверждён. Донаты с кодом не подошли: %s",
                prefix,
                "; ".join(code_seen[:LOG_DONATIONS]),
            )
            return

        newest = "; ".join(
            DonationRepository._describe(donation)
            for donation in donations[:LOG_DONATIONS]
        )
        logger.warning(
            "%s не подтверждён — среди %s донатов кода нет. Свежие донаты: %s",
            prefix,
            len(donations),
            newest,
        )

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

        donations = await _fetch_donations(db)

        match = None
        # Донаты, в которых код есть, но что-то не сошлось, — самое важное для лога
        code_seen: list[str] = []
        for donation in donations:
            problem = DonationRepository._match_problem(donation, payment)
            if problem is None:
                used = await DonationRepository.get_by_external_id(db, str(donation.id))
                if used is not None and used.id != payment.id:
                    code_seen.append(
                        f"{DonationRepository._describe(donation)} — уже зачтён "
                        f"платежом {used.id}"
                    )
                    continue
                match = donation
                break
            if problem != NO_CODE_REASON:
                code_seen.append(
                    f"{DonationRepository._describe(donation)} — {problem}"
                )

        if match is None:
            DonationRepository._log_miss(payment, donations, code_seen)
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

        logger.info(
            "DonationAlerts: платёж %s (%s) подтверждён донатом %s",
            payment.id,
            payment.code,
            DonationRepository._describe(match),
        )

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
