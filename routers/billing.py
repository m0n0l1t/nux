from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.config import TARIFF_TYPES, WIREGUARD_PRICE_STARS
from core.schemas import BalanceResponse, PaymentRecord
from db.database import get_db
from db.models import User
from db.repositories import PaymentRepository, UserRepository

router = APIRouter(prefix="/billing", tags=["Billing"])

@router.get("/balance", response_model=BalanceResponse)
async def get_balance(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Получить текущий баланс пользователя"""
    balance = await UserRepository.get_balance(db, current_user.id)
    return BalanceResponse(balance_stars=balance, username=current_user.username or "")

@router.get("/payments", response_model=list[PaymentRecord])
async def get_payments(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Получить историю платежей пользователя"""
    payments = await PaymentRepository.get_by_user(db, current_user.id)
    return payments

@router.get("/tariffs")
async def get_tariffs():
    """Получить доступные тарифы"""
    return {
        "wireguard": {
            "price_stars": WIREGUARD_PRICE_STARS,
            "period_days": 30,
            "tariff_types": TARIFF_TYPES
        },
        "remnawave": {
            "price_stars": 0,
            "description": "Мобильный — подписка VLESS через Remnawave (оформляется в боте)"
        }
    }
