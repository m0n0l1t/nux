from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.config import (
    DONATION_ALERTS_CURRENCY,
    DONATION_ALERTS_DONATION_URL,
    DONATION_ALERTS_ENABLED,
    DONATION_ALERTS_PLANS,
    build_donation_message,
)
from core.schemas import (
    DonationIntentRequest,
    DonationIntentResponse,
    DonationPaymentRecord,
    DonationPlanResponse,
    DonationPlansResponse,
    DonationStatusResponse,
)
from db.database import get_db
from db.models import User
from db.repositories import DonationRepository, ServiceRepository

router = APIRouter(prefix="/donations", tags=["Donations"])

NOT_CONFIGURED = "Оплата через DonationAlerts не настроена"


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
    )


@router.get("/plans", response_model=DonationPlansResponse)
async def get_donation_plans():
    """Тарифы оплаты через DonationAlerts: сколько денег за сколько дней."""
    return DonationPlansResponse(
        enabled=DONATION_ALERTS_ENABLED,
        currency=DONATION_ALERTS_CURRENCY,
        plans=[DonationPlanResponse(**plan) for plan in DONATION_ALERTS_PLANS],
    )


@router.post("/intent", response_model=DonationIntentResponse)
async def create_donation_intent(
    request: DonationIntentRequest,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Готовит платёж: код для сообщения и ссылку на страницу донатов."""
    if not DONATION_ALERTS_ENABLED:
        raise HTTPException(503, NOT_CONFIGURED)

    service = await ServiceRepository.get_by_id(db, request.service_id, current_user.id)
    if not service:
        raise HTTPException(404, "Услуга не найдена")

    try:
        payment = await DonationRepository.create_intent(
            db, current_user.id, service.id, request.plan_id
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
        raise HTTPException(404, "Платёж не найден")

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
        days=payment.days if payment.status == "success" else 0,
        expiration_date=expiration,
    )


@router.get("/payments", response_model=list[DonationPaymentRecord])
async def list_donation_payments(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """История платежей через DonationAlerts."""
    return await DonationRepository.list_by_user(db, current_user.id)
