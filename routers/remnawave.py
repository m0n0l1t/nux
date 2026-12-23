from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.roles import is_lifetime_expiration
from core.schemas import RemnawaveCreateRequest, RemnawaveResponse
from core.utils import days_left
from db.database import get_db
from db.models import Service, User
from db.repositories import RemnawaveRepository, ServiceRepository

router = APIRouter(prefix="/remnawave", tags=["Remnawave"])

SERVICE_TYPE = "remnawave"


def _to_response(service: Service) -> RemnawaveResponse:
    return RemnawaveResponse(
        id=service.id,
        name=service.name,
        link=service.link,
        expiration_date=service.expiration_date,
        days_left=days_left(service.expiration_date) if service.expiration_date else 0,
        lifetime=is_lifetime_expiration(service.expiration_date),
        is_active=service.is_active,
    )


@router.post("", response_model=RemnawaveResponse)
async def create_subscription(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
    request: RemnawaveCreateRequest | None = None,
):
    """Создаёт подписку VLESS в Remnawave. Без названия придумаем забавное."""
    svc = await RemnawaveRepository.create_for_user(
        db, current_user.id, request.name if request else None
    )
    return _to_response(svc)


@router.get("", response_model=list[RemnawaveResponse])
async def list_subscriptions(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    services = await ServiceRepository.get_by_user(db, current_user.id)
    return [
        _to_response(s)
        for s in services
        if s.service_type == SERVICE_TYPE
    ]


@router.delete("/{service_id}")
async def delete_subscription(
    service_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    svc = await ServiceRepository.get_by_id(db, service_id, current_user.id)
    if not svc or svc.service_type != SERVICE_TYPE:
        raise HTTPException(404, "Подписка не найдена")
    await RemnawaveRepository.delete(db, svc)
    return {"ok": True}
