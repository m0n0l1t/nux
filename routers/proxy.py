from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.auth import get_current_user
from core.schemas import ProxyServiceResponse
from core.utils import days_left
from db.database import get_db
from db.models import User
from db.repositories import ServiceRepository

router = APIRouter(prefix="/proxy", tags=["Proxy"])


@router.get("", response_model=ProxyServiceResponse)
async def get_proxy(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    name = f"{current_user.username}_proxy"
    proxy = await ServiceRepository.get_by_user_name_type(
        db, current_user.id, name, "proxy"
    )
    if not proxy:
        raise HTTPException(404, "Proxy service not found")

    return ProxyServiceResponse(
        id=proxy.id,
        name=proxy.name,
        expiration_date=proxy.expiration_date,
        proxy_link=proxy.link,
        days_left=days_left(proxy.expiration_date),
    )
