import asyncio
import secrets
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import (
    DONATION_ALERTS_ACCESS_TOKEN,
    DONATION_ALERTS_API_URL,
    DONATION_ALERTS_CLIENT_ID,
    DONATION_ALERTS_CLIENT_SECRET,
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_OAUTH_URL,
    DONATION_ALERTS_REFRESH_TOKEN,
    DONATION_ALERTS_SCOPE,
    SUBSCRIPTION_PERIOD_DAYS,
    donation_amount,
)
from core.logger import logger
from db.models import DonationAlertToken, DonationPayment, DonationPaymentDonation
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
        db: AsyncSession, user_id: int, services_count: int
    ) -> DonationPayment:
        """Создаёт (или переиспользует) платёж за все услуги пользователя.

        Сумма считается по числу услуг: цена за услугу × количество. Платёж
        покрывает все услуги сразу — после подтверждения дни добавятся каждой.
        """
        if services_count <= 0:
            raise ValueError("Сначала создайте услугу")

        existing = await DonationRepository.get_pending(
            db, user_id, SUBSCRIPTION_PERIOD_DAYS
        )
        if existing is not None:
            return existing

        payment = DonationPayment(
            user_id=user_id,
            service_id=None,
            all_services=True,
            code=generate_code(),
            amount=donation_amount(services_count),
            currency=DONATION_ALERTS_CURRENCY,
            days=SUBSCRIPTION_PERIOD_DAYS,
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
        db: AsyncSession, user_id: int, days: int
    ) -> DonationPayment | None:
        """Незавершённый платёж за все услуги на тот же период, если он есть."""
        result = await db.execute(
            select(DonationPayment)
            .where(
                DonationPayment.user_id == user_id,
                DonationPayment.all_services.is_(True),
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
    def _days_for(payment: DonationPayment, donation) -> int:
        """Сколько дней начислить за донат — пропорционально сумме тарифа.

        Донат в размере тарифа даёт `payment.days` дней, донат на 250 при
        тарифе 100 за 30 дней — 75. Меньше тарифа быть не может: такой донат
        не проходит сверку `_match_problem`.
        """
        expected = float(payment.amount)
        if expected <= 0:
            return payment.days
        try:
            amount = float(donation.amount)
        except (TypeError, ValueError):
            return payment.days
        return max(payment.days, round(payment.days * amount / expected))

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
    def credited_days(payment: DonationPayment) -> int:
        """Сколько дней начислено по факту.

        У платежей, подтверждённых до появления `credited_days`, в базе NULL —
        для них отдаём дни тарифа.
        """
        return payment.credited_days or payment.days

    @staticmethod
    async def _credited(
        db: AsyncSession, payment: DonationPayment, donation_ids: list[str]
    ) -> dict[str, int]:
        """Что уже зачтено: {id доната: id платежа} по кандидатам и этому платежу."""
        if not donation_ids:
            return {}
        result = await db.execute(
            select(DonationPaymentDonation).where(
                or_(
                    DonationPaymentDonation.payment_id == payment.id,
                    DonationPaymentDonation.donation_id.in_(donation_ids),
                )
            )
        )
        return {row.donation_id: row.payment_id for row in result.scalars().all()}

    @staticmethod
    async def verify(db: AsyncSession, payment: DonationPayment) -> DonationPayment:
        """Проверяет донаты в DonationAlerts и начисляет дни подписки.

        Зачитывает все донаты, в сообщении которых есть код платежа, а сумма не
        меньше ожидаемой. Донатов с одним кодом может быть несколько (пользователь
        отправил несколько раз): дни начисляются за каждый пропорционально сумме
        тарифа (`_days_for`). Один донат зачитывается один раз — его id попадает
        в `donation_payment_donations`.
        """
        donations = await _fetch_donations(db)

        matched = []
        # Донаты, в которых код есть, но что-то не сошлось, — самое важное для лога
        code_seen: list[str] = []
        for donation in donations:
            problem = DonationRepository._match_problem(donation, payment)
            if problem is None:
                matched.append(donation)
            elif problem != NO_CODE_REASON:
                code_seen.append(
                    f"{DonationRepository._describe(donation)} — {problem}"
                )

        if not matched:
            DonationRepository._log_miss(payment, donations, code_seen)
            return payment

        credited = await DonationRepository._credited(
            db, payment, [str(donation.id) for donation in matched]
        )

        fresh = []
        seen_ids: set[str] = set()
        for donation in matched:
            donation_id = str(donation.id)
            if donation_id in seen_ids:
                # API иногда отдаёт один и тот же донат дважды
                continue
            seen_ids.add(donation_id)
            used_by = credited.get(donation_id)
            if used_by == payment.id:
                # Этот донат уже начислен этому платежу — дни не повторяем
                continue
            if used_by is not None:
                code_seen.append(
                    f"{DonationRepository._describe(donation)} — уже зачтён "
                    f"платежом {used_by}"
                )
                continue
            # Платежи, подтверждённые до появления таблицы зачётов, помнят
            # только первый донат — он лежит в `external_id`
            legacy = await DonationRepository.get_by_external_id(db, donation_id)
            if legacy is not None:
                if legacy.id != payment.id:
                    code_seen.append(
                        f"{DonationRepository._describe(donation)} — уже зачтён "
                        f"платежом {legacy.id}"
                    )
                continue
            fresh.append(donation)

        if not fresh:
            if payment.status == "success":
                logger.info(
                    "DonationAlerts: платёж %s (%s) уже оплачен, новых донатов нет",
                    payment.id,
                    payment.code,
                )
            else:
                DonationRepository._log_miss(payment, donations, code_seen)
            return payment

        total_days = 0
        for donation in fresh:
            days = DonationRepository._days_for(payment, donation)
            db.add(
                DonationPaymentDonation(
                    payment_id=payment.id,
                    donation_id=str(donation.id),
                    days=days,
                    amount=float(donation.amount),
                )
            )
            total_days += days
            logger.info(
                "DonationAlerts: платёж %s (%s) подтверждён донатом %s — +%s дн.",
                payment.id,
                payment.code,
                DonationRepository._describe(donation),
                days,
            )

        if payment.external_id is None:
            # Первый донат остаётся в `external_id`: по нему ищут старые платежи
            payment.external_id = str(fresh[0].id)
        if payment.message is None:
            payment.message = (fresh[0].message or "")[:255] or None
        payment.status = "success"
        payment.completed_at = datetime.now(UTC).replace(tzinfo=None)
        payment.credited_days = (payment.credited_days or 0) + total_days

        if payment.all_services:
            # Платёж за все услуги: дни получает каждая услуга пользователя.
            services = await ServiceRepository.get_by_user(db, payment.user_id)
            if services:
                for service in services:
                    ServiceRepository.extend_expiration(service, total_days)
            else:
                logger.warning(
                    "DonationAlerts: платёж %s подтверждён, но у пользователя %s "
                    "нет услуг — начислять некуда",
                    payment.id,
                    payment.user_id,
                )
        else:
            service = None
            if payment.service_id is not None:
                service = await ServiceRepository.get_by_id(
                    db, payment.service_id, payment.user_id
                )

            if service is not None:
                ServiceRepository.extend_expiration(service, total_days)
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
