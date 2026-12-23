import time
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.config import (
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_DONATION_URL,
    DONATION_ALERTS_ENABLED,
    DONATION_SERVICE_PRICE,
    SUBSCRIPTION_PERIOD_DAYS,
    build_donation_message,
    donation_amount,
)
from core.schemas import (
    DonationIntentResponse,
    DonationPaymentRecord,
    DonationPayStatusResponse,
    DonationPlanResponse,
    DonationPlansResponse,
    DonationStatusResponse,
)
from db.database import get_db
from db.models import User
from db.repositories import DonationRepository, ServiceRepository

router = APIRouter(prefix="/donations", tags=["Donations"])

# Страница оплаты лежит вне `/static`: иначе её читал бы любой гость,
# даже не открывая платёж. Отдаём только по существующему коду.
_WEBAPP_DIR = Path(__file__).resolve().parent.parent / "webapp"

NOT_CONFIGURED = "Оплата через DonationAlerts не настроена"
PAYMENT_NOT_FOUND = "Платёж не найден"

# Страница оплаты сама опрашивает статус, а каждый check — запрос в API
# DonationAlerts. Пауза гасит случайные повторные нажатия и чужие запросы.
CHECK_COOLDOWN_SECONDS = 5.0
_last_check: dict[str, float] = {}
_MAX_COOLDOWN_KEYS = 1024


def _intent_response(payment) -> DonationIntentResponse:
    """Платёж в ответ API: код, готовый текст сообщения и ссылка на донаты."""
    return DonationIntentResponse(
        id=payment.id,
        status=payment.status,
        code=payment.code,
        message=build_donation_message(payment.code),
        donation_url=DONATION_ALERTS_DONATION_URL or "",
        amount=payment.amount,
        currency=payment.currency,
        days=payment.days,
        all_services=bool(payment.all_services),
    )


@router.get("/plans", response_model=DonationPlansResponse)
async def get_donation_plans(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Условия оплаты: цена за услугу и сумма по числу услуг пользователя."""
    services = await ServiceRepository.get_by_user(db, current_user.id)
    count = len(services)
    plans = []
    if count:
        plans.append(
            DonationPlanResponse(
                id=f"{SUBSCRIPTION_PERIOD_DAYS}d",
                days=SUBSCRIPTION_PERIOD_DAYS,
                amount=donation_amount(count),
                currency=DONATION_ALERTS_CURRENCY,
            )
        )
    return DonationPlansResponse(
        enabled=DONATION_ALERTS_ENABLED,
        currency=DONATION_ALERTS_CURRENCY,
        price_per_service=DONATION_SERVICE_PRICE,
        services_count=count,
        plans=plans,
    )


@router.post("/intent", response_model=DonationIntentResponse)
async def create_donation_intent(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Готовит платёж за все услуги: код для сообщения и ссылку на донаты."""
    if not DONATION_ALERTS_ENABLED:
        raise HTTPException(503, NOT_CONFIGURED)

    services = await ServiceRepository.get_by_user(db, current_user.id)
    if not services:
        raise HTTPException(400, "Сначала создайте услугу")

    try:
        payment = await DonationRepository.create_intent(
            db, current_user.id, len(services)
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

    return _intent_response(payment)


@router.post("/intent/{payment_id}/check", response_model=DonationStatusResponse)
async def check_donation_intent(
    payment_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Проверяет донат в API и зачисляет дни, если он найден."""
    if not DONATION_ALERTS_ENABLED:
        raise HTTPException(503, NOT_CONFIGURED)

    payment = await DonationRepository.get_by_id(db, payment_id, current_user.id)
    if not payment:
        raise HTTPException(404, PAYMENT_NOT_FOUND)

    try:
        payment = await DonationRepository.verify(db, payment)
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(502, "DonationAlerts недоступен, попробуйте позже") from exc

    expiration = None
    if payment.service_id is not None:
        service = await ServiceRepository.get_by_id(
            db, payment.service_id, current_user.id
        )
        expiration = service.expiration_date if service else None

    return DonationStatusResponse(
        id=payment.id,
        status=payment.status,
        days=DonationRepository.credited_days(payment)
        if payment.status == "success"
        else 0,
        expiration_date=expiration,
    )


@router.get("/payments", response_model=list[DonationPaymentRecord])
async def list_donation_payments(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """История платежей через DonationAlerts."""
    return await DonationRepository.list_by_user(db, current_user.id)


# ---- Публичная страница оплаты ----


async def _pay_status(db: AsyncSession, payment) -> DonationPayStatusResponse:
    """Данные страницы оплаты: код, сумма, срок и статус."""
    service = None
    if payment.service_id is not None:
        service = await ServiceRepository.get_by_id(
            db, payment.service_id, payment.user_id
        )

    return DonationPayStatusResponse(
        code=payment.code,
        status=payment.status,
        amount=payment.amount,
        currency=payment.currency,
        days=DonationRepository.credited_days(payment),
        message=build_donation_message(payment.code),
        donation_url=DONATION_ALERTS_DONATION_URL or "",
        service_name="Все услуги"
        if payment.all_services
        else (service.name if service else None),
        service_type=service.service_type if service else None,
        expiration_date=service.expiration_date if service else None,
    )


@router.get("/pay/{code}", response_class=FileResponse, include_in_schema=False)
async def donation_pay_page(
    code: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Страница статуса оплаты — только для существующего кода платежа.

    Проверка кода важна для скрытности: любой `/pay/<случайный>` иначе
    открывал бы страницу с упоминанием сервиса оплаты.
    """
    payment = await DonationRepository.get_by_code(db, code)
    if payment is None:
        raise HTTPException(404, PAYMENT_NOT_FOUND)
    return FileResponse(_WEBAPP_DIR / "donation_pay.html")


@router.get("/pay/{code}/status", response_model=DonationPayStatusResponse)
async def get_donation_pay_status(
    code: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Статус платежа по коду — без авторизации, чтобы страница открывалась из бота."""
    payment = await DonationRepository.get_by_code(db, code)
    if payment is None:
        raise HTTPException(404, PAYMENT_NOT_FOUND)
    return await _pay_status(db, payment)


@router.post("/pay/{code}/check", response_model=DonationPayStatusResponse)
async def check_donation_pay_status(
    code: str,
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Проверяет донат и возвращает статус платежа для страницы оплаты."""
    payment = await DonationRepository.get_by_code(db, code)
    if payment is None:
        raise HTTPException(404, PAYMENT_NOT_FOUND)
    if not DONATION_ALERTS_ENABLED:
        raise HTTPException(503, NOT_CONFIGURED)

    now = time.monotonic()
    if payment.status != "success":
        last = _last_check.get(payment.code, 0.0)
        if now - last < CHECK_COOLDOWN_SECONDS:
            return await _pay_status(db, payment)

        if len(_last_check) >= _MAX_COOLDOWN_KEYS:
            _last_check.clear()
        _last_check[payment.code] = now

        try:
            payment = await DonationRepository.verify(db, payment)
        except (httpx.HTTPError, RuntimeError) as exc:
            raise HTTPException(
                502, "DonationAlerts недоступен, попробуйте позже"
            ) from exc

    return await _pay_status(db, payment)
